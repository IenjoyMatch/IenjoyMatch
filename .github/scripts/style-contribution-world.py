"""Style the columns, animation, and summary of the generated chart."""

import re
import sys
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree


MONTH_HUES = (0, 30, 51, 79, 113, 156, 185, 211, 235, 264, 292, 325)
# Low columns are lighter. Tall columns have stronger color contrast.
INTENSITY = ((70, 75), (76, 62), (81, 52), (86, 43))
FACE_SHADE = {"top": 0, "left": 9, "right": 16}
SHADE_THRESHOLDS = (0.25, 0.5, 0.75)
EMPTY_COLORS = {"top": "#efefef", "left": "#c8c8c8", "right": "#a7a7a7"}
GROWTH_DURATION = "1.15s"
MAX_GROWTH = 72

DATE_RANGE = re.compile(r'>(\d{4}-\d{2}-\d{2}) / (\d{4}-\d{2}-\d{2})</text>')
BAR = re.compile(
    r'(<g transform="translate\([^"]+\)">)'
    r'((?:<animateTransform\b[^>]*></animateTransform>)?'
    r'<rect\b[^>]* class="cont-top-p\d+-[0-4]".*?</g>)',
    re.DOTALL,
)
OLD_COLORS = re.compile(r'^\.cont-(?:top|left|right)-p\d+-[0-4] \{[^{}]+\}\n?', re.MULTILINE)
ANIMATION_TIMING = re.compile(r'(<animate(?:Transform)?\b[^>]*\bdur=)"3s"')
TOTALS = re.compile(
    r'<g><text\b[^>]*\bx="384"[^>]*>[^<]+</text>'
    r'<text\b[^>]*>contributions</text>'
    r'(?:<g\b[^>]*><path\b[^>]*></path></g>'
    r'<text\b[^>]*>[^<]+<title>[^<]+</title></text>){2}'
)


def color_rules():
    rules = []
    for face, shade in FACE_SHADE.items():
        rules.append(f".cont-{face}-empty {{ fill: {EMPTY_COLORS[face]}; }}")
        for month, hue in enumerate(MONTH_HUES, start=1):
            for level, (saturation, lightness) in enumerate(INTENSITY, start=1):
                rules.append(
                    f".cont-{face}-m{month:02d}-{level} "
                    f"{{ fill: hsl({hue}, {saturation}%, {lightness - shade}%); }}"
                )
    return "\n".join(rules)


def animation_growth(animation):
    start, end = animation.get("values").split(";")
    x, base_y = start.split()
    top_y = end.split()[1]
    return x, float(base_y), float(base_y) - float(top_y)


def contribution_count(motion):
    growth = animation_growth(motion)[2]
    # Invert the pinned generator's logarithmic scale to get the daily count.
    return round(20 * (10 ** (growth / 144) - 1)) if growth else 0


def scale_bar(bar, motion, fraction):
    x, base_y, growth = animation_growth(motion)
    new_growth = MAX_GROWTH * fraction
    end = f"{x} {base_y - new_growth:.2f}"
    bar.set("transform", f"translate({end})")
    motion.set("values", f"{motion.get('values').split(';')[0]};{end}")

    for face in bar.findall("rect")[1:]:
        height_animation = face.find("animate")
        start_height, end_height = map(float, height_animation.get("values").split(";"))
        height = f"{start_height + (end_height - start_height) * new_growth / growth:.2f}"
        face.set("height", height)
        height_animation.set("values", f"{start_height:g};{height}")


def align_summary(svg):
    match = TOTALS.search(svg)
    if match is None:
        raise ValueError("Expected contribution, star, and fork totals")

    old = ElementTree.fromstring(f"{match[0]}</g>")
    contributions, _, star, stars, fork, forks = old
    activity_icon = ElementTree.Element("path", {
        "d": "M1 5h3v3H1zM6 5h3v3H6zM11 5h3v3h-3z"
             "M1 10h3v3H1zM6 10h3v3H6zM11 10h3v3h-3z",
        "class": "fill-fg",
    })
    metrics = (
        (404, contributions, "Contributions", activity_icon, "0 2 15 14"),
        (570, stars, "Stars", star.find("path"), "0.5 0 15 15"),
        (736, forks, "Forks", fork.find("path"), "2 0.75 12 14.5"),
    )
    summary = ElementTree.Element("g", {"id": "overview-totals"})

    for center, count, label, path, view_box in metrics:
        group = ElementTree.SubElement(summary, "g")
        icon_size, gap = 22, 9
        count_width = 16 * len(count.text)
        left = center - (icon_size + gap + count_width) / 2
        icon = ElementTree.SubElement(group, "svg", {
            "x": f"{left:g}",
            "y": "786",
            "width": str(icon_size),
            "height": str(icon_size),
            "viewBox": view_box,
        })
        icon.append(path)
        count.set("x", f"{left + icon_size + gap:g}")
        count.set("y", "808")
        count.set("text-anchor", "start")
        count.set("style", "font-size: 28px; font-weight: bold; font-variant-numeric: tabular-nums;")
        count.set("class", "fill-strong")
        group.append(count)
        ElementTree.SubElement(group, "text", {
            "x": str(center),
            "y": "836",
            "class": "fill-weak",
            "text-anchor": "middle",
            "style": "font-size: 18px;",
        }).text = label

    # The generator keeps the date in the same group as the old totals.
    return svg[:match.start()] + ElementTree.tostring(
        summary, encoding="unicode", short_empty_elements=False
    ) + "<g>" + svg[match.end():]


def style_contribution_world(svg):
    # The pinned generator writes one group per calendar day in chronological order.
    period = DATE_RANGE.search(svg)
    bars = list(BAR.finditer(svg))
    if period is None or not bars:
        raise ValueError("Expected the upstream animated contribution chart")
    start, end = map(date.fromisoformat, period.groups())
    if len(bars) != (end - start).days + 1:
        raise ValueError("Contribution columns do not match the chart's date range")

    columns = [ElementTree.fromstring(bar[0]) for bar in bars]
    animations = [column.find("animateTransform") for column in columns]
    counts = [
        contribution_count(motion) if motion is not None else 0
        for motion in animations
    ]
    maximum = max(counts)
    output = []
    cursor = 0
    for offset, (match, column, motion, count) in enumerate(
        zip(bars, columns, animations, counts)
    ):
        day = start + timedelta(days=offset)
        faces = column.findall("rect")
        if len(faces) != 3:
            raise ValueError(f"Expected three faces on {day}")
        is_empty = faces[0].get("class").endswith("-0")
        if is_empty != (count == 0) or (motion is None) != is_empty:
            raise ValueError(f"Unexpected column animation on {day}")
        palette = "empty"
        if motion is not None:
            fraction = count / maximum
            scale_bar(column, motion, fraction)
            level = 1 + sum(fraction >= threshold for threshold in SHADE_THRESHOLDS)
            palette = f"m{day.month:02d}-{level}"
        for face_name, face in zip(FACE_SHADE, faces):
            face.set("class", f"cont-{face_name}-{palette}")
        output.append(svg[cursor:match.start()])
        output.append(ElementTree.tostring(
            column, encoding="unicode", short_empty_elements=False
        ))
        cursor = match.end()

    svg = "".join(output) + svg[cursor:]
    svg = OLD_COLORS.sub("", svg)
    svg = svg.replace("</style>", f"{color_rules()}\n</style>", 1)
    svg = ANIMATION_TIMING.sub(rf'\g<1>"{GROWTH_DURATION}"', svg)
    return align_summary(svg)


if __name__ == "__main__":
    source, destination = map(Path, sys.argv[1:])
    styled_svg = style_contribution_world(source.read_text(encoding="utf-8"))
    destination.write_text(styled_svg, encoding="utf-8", newline="\n")
