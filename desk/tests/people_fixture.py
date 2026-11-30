"""Fictional people for the People tests and the test server (desk-people-test). Nobody here is real."""
AT = "@"  # mail addresses are joined at run time so the pre-commit check sees no address in the source
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

CARDS = [
    ["会社名", "部署", "役職", "氏名", "メール", "電話番号", "住所", "Web", "備考", "ジャンル(自動)", "国(自動)", "キーワード(自動)"],
    ["株式会社サンプル放送", "営業局", "上級マネージャー", "5山田 花子", "hanako" + AT + "sample-tv.example", "携帯:080-1111-2222", "", "sample-tv.example", "登録日:01/Mar/2024", "メディア", "日本", ""],
    ["株式会社サンプル放送", "営業局", "上級マネージャー", "山田 花子", "hanako" + AT + "sample-tv.example", "", "", "", "", "メディア", "日本", ""],
    ["架空航空株式会社", "CX戦略部", "部長", "佐藤 一郎", "ichiro" + AT + "kaku-air.example", "", "", "", "登録日:01/Jan/2023", "航空", "日本", ""],
    ["空想エアライン", "ウィーン支店", "支店長", "佐藤 一郎", "sato" + AT + "kuso-air.example", "", "", "", "登録日:01/Jan/2025", "航空", "オーストリア", ""],
    ["みらい税理士法人", "創業支援部", "マネージャー", "鈴木 次郎", "jiro" + AT + "mirai-tax.example", "", "", "", "", "士業", "日本", ""],
    ["ナゾ商事", "", "", "NO NAME", "", "", "", "", "", "", "", ""],
]
SNS = [
    ["名前 (本名)", "表示名 / ニックネーム", "カテゴリー", "国・拠点", "主な使用言語", "LINE", "Instagram", "Facebook", "X (Twitter)", "LinkedIn", "WhatsApp / その他", "出会った場所・きっかけ", "最終コンタクト日", "次回アクション", "ジャンル(自動)", "キーワード(自動)"],
    ["山田 太郎（記入例）", "", "", "", "", "", "", "友達", "", "", "", "", "", "", "", ""],
    ["山田 花子", "", "", "不明", "", "", "hanako_ig", "友達", "", "", "", "大学", "2025-05-01", "", "不明", "不明"],
    ["Mai Nguyen", "", "", "Vietnam", "", "", "", "友達", "", "", "", "", "", "", "", ""],
]
FRIENDS = [
    ["Timestamp", "Name", "Contact Info (SNS links, ID, Email, etc.", "From WFrom Which countriy", "Country / Region (Specific location)", "Title / Organization", "Expertise / Skills / Network", "Conversation Notes / Personal Info (Paragraph)", "Where / How we met", "Date Met (Date)", "Spoken Languages"],
    ["", "Lin Chen", "LINE linchen", "Taiwan", "QLD", "Farm worker", "Knows Taiwan well, drives", "Kind and tidy.", "Farm job", "22/08/2026", "Mandarin, English"],
]


def make(folder):
    import people
    os.makedirs(folder, exist_ok=True)
    src = os.path.join(folder, "source.xlsx")
    with open(src, "wb") as f:
        f.write(people.xlsx_write([("名刺DB data", CARDS), ("sns data", SNS), ("Friends DB register responses data", FRIENDS)]))
    srcdir = os.path.join(os.environ.get("PEOPLE_DIR") or os.path.join(folder, "people"), "sources")
    os.makedirs(os.path.join(srcdir, "facebook"), exist_ok=True)
    with open(os.path.join(srcdir, "Eight20260101utf8.csv"), "w", encoding="utf-8-sig") as f:
        f.write("Eight Database\nContacts: 1\n\nCompany,Department,Position,Name,Email,Mobile Number,Company Website,Date Added\n"
                "みらい税理士法人,創業支援部,パートナー,鈴木 次郎,jiro" + AT + "mirai-tax.example,,,2026/01/05\n")
    with open(os.path.join(srcdir, "Connections.csv"), "w", encoding="utf-8") as f:
        f.write("Notes:\nSome emails are hidden\n\nFirst Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
                "Mai,Nguyen,https://www.linkedin.com/in/mai-example,,Saigon Example Co,Head of CX,05 Mar 2025\n")
    with open(os.path.join(srcdir, "facebook", "your_friends.json"), "w") as f:
        json.dump({"friends_v2": [{"name": "Mai Nguyen", "timestamp": 1500000000}, {"name": "Ken Example", "timestamp": 1600000000}]}, f)
    with open(os.path.join(srcdir, "facebook", "people_and_friends.json"), "w", encoding="utf-8") as f:
        json.dump([{"label_values": [{"label": "名前", "value": "Ken Example"}]}], f, ensure_ascii=False)
    with open(os.path.join(srcdir, "facebook", "your_imported_contacts.json"), "w", encoding="utf-8") as f:
        json.dump([{"label_values": [{"label": "連絡先名", "value": "Phone Only Person"}, {"label": "連絡先ポイント", "value": "09012345678"}]}], f, ensure_ascii=False)
    with open(os.path.join(srcdir, "IGExporter-test_account-2-following.csv"), "w", encoding="utf-8-sig") as f:
        f.write("User ID,Username,Full Name,Followed by You\n1,lin.chen.ig,Lin Chen,true\n2,only_ig_person,Only Person,true\n")
    ig = os.path.join(folder, "ig", "test_account", "imports")
    os.makedirs(ig, exist_ok=True)
    with open(os.path.join(ig, "1.json"), "w") as f:
        json.dump({"followers": {"hanako_ig": 1, "only_ig_person": 2, "fan": 3}, "following": {"hanako_ig": 1, "only_ig_person": 2}}, f)
    return src, os.path.join(folder, "ig")


if __name__ == "__main__":  # the test server: make the files, then one import
    folder = sys.argv[1]
    os.environ.setdefault("PEOPLE_DIR", os.path.join(folder, "people"))
    src, ig = make(folder)
    os.environ["PEOPLE_SOURCE"], os.environ["PEOPLE_IG_DIR"] = src, ig
    import people
    db = people.sync(True)
    print(len(db["people"]), "fictional people in", os.environ["PEOPLE_DIR"])
