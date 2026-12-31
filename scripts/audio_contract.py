# SPDX-License-Identifier: GPL-2.0-only
"""Check only the audio links selected by this board."""

from pathlib import Path

from board_plan import Plan, current
from peripheral_contract import expect, properties, read


def enabled(plan: Plan) -> set[str]:
    """Select common resources and the active codecs."""
    return {"*", *(link.split(":")[0] for link in plan.board["audio_links"])}


def check_audio_modules(files: dict[str, bytes], plan: Plan | None = None) -> None:
    """Require driver controls and the matching OF aliases."""
    plan = plan or current()
    aliases = files["modules.alias"].decode().splitlines()
    for row in plan.soc["audio_drivers"]:
        codec, module, compatible, control = row.split(maxsplit=3)
        if codec not in enabled(plan):
            continue
        matches = [
            body for path, body in files.items() if path.endswith("/" + module + ".ko")
        ]
        alias = f"alias of:N*T*C{compatible} {module.replace('-', '_')}"
        if (
            len(matches) != 1
            or control.encode() not in matches[0]
            or alias not in aliases
        ):
            raise ValueError(f"Invalid audio module or alias: {module}")


def check_audio_nodes(dtb: Path, name: str, plan: Plan | None = None) -> None:
    """Compare ordered ALSA links and each active codec's register contract."""
    plan = plan or current()
    expect(dtb, "/sound", "simple-audio-card,name", name, "s")
    selected = enabled(plan)
    properties(
        dtb,
        plan,
        [
            row.partition(" ")[2]
            for row in plan.soc["audio_properties"]
            if row.partition(" ")[0] in selected
        ],
    )
    codecs = dict(row.split() for row in plan.soc["audio_codecs"])
    cpu = read(dtb, plan.soc["aiao_node"], "phandle")
    for index, item in enumerate(plan.board["audio_links"]):
        key, port = item.split(":")
        link = f"/sound/simple-audio-card,dai-link@{index}"
        expect(dtb, link, "reg", f"{index:x}")
        expect(dtb, link + "/cpu", "sound-dai", f"{cpu} {int(port):x}")
        expect(dtb, link + "/codec", "sound-dai", read(dtb, codecs[key], "phandle"))
