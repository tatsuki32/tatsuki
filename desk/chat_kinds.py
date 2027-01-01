"""Writes secretary/src/kinds.js from lifelog.KINDS, so the chat in the cloud and the Desk check records by the same table.
  python3 desk/chat_kinds.py          (desk/tests/test_secretary_chat.py fails when the two drift apart)"""
import json
import os

import lifelog

PATH = os.path.join(lifelog.ROOT, "..", "secretary", "src", "kinds.js")
LEAVE = ("screen_time", "meal_screen")  # the Mac measures one, the other is a day's total that no one types


def text():
    out = {}
    for kind, spec in lifelog.KINDS.items():
        out[kind] = {"label": spec["label"], "chat": kind not in LEAVE, "values": {
            k: ({"label": r["label"], "text": r["text"]} if r.get("text") else {"label": r["label"], "lo": r["lo"], "hi": r["hi"], "unit": r["unit"]})
            for k, r in spec["values"].items()}}
    rows = ",\n".join(f"  {k}: {json.dumps(v, ensure_ascii=False)}" for k, v in out.items())
    return "/* Made by desk/chat_kinds.py from desk/lifelog.py (KINDS). Do not edit by hand. */\nexport const KINDS = {\n" + rows + "\n};\n"


if __name__ == "__main__":
    with open(PATH, "w", encoding="utf-8") as f:
        f.write(text())
    print("wrote", os.path.relpath(PATH))
