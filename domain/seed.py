"""Install inventively named workshop pieces with bounded mock permissions."""
from domain import dialogue, evidence, permissions
from domain.inputs import now, serial

GALLERY = "GALLERY-ORBIT"
STAR = "WORK-ORBIT"
SAIL = "WORK-SAIL"
MOSS = "WORK-MOSS"


def seed(conn):
    conn.execute("INSERT OR IGNORE INTO art_galleries VALUES (?,?)", (GALLERY, "纸轨展集的虚构触色版"))
    conn.execute("INSERT OR IGNORE INTO art_galleries VALUES ('GALLERY-ELSE','另一虚构临展的选画')")

    works = [
        (STAR, GALLERY, "INTAKE-STAR", "纸星绕环", "一张灰纸上的星轨和透明线条。",
         "剪入三段蓝纸，用细点胶固定层次。", "以多层星光和空白圆圈构成纸环。",
         "SHEET-STAR", ["灰纸", "星轨", "圆圈"]),
        (SAIL, GALLERY, "INTAKE-SAIL", "折帆日记", "纸帆靠在暗蓝格线上，正面留白。",
         "使用专有黏膜制版并擦出凹槽。", "图案由秘密云镶面构成。",
         "SHEET-SAIL", ["制版", "云样"]),
        (MOSS, "GALLERY-ELSE", "INTAKE-MOSS", "苔线迷径", "绿色折线铺满格子底板。",
         "以叠纸着色形成凸凹表面。", "苔纹布置在方形边缘。",
         "SHEET-MOSS", ["折线", "苔纹"]),
    ]
    for key, gallery, intake, title, summary, technique, motif, reference, tags in works:
        conn.execute("INSERT OR IGNORE INTO catalog_works VALUES (?,?,?,1)", (key, gallery, intake))
        conn.execute("INSERT OR IGNORE INTO work_editions VALUES (?,1,?,?,?,?,?,?)",
                     (key, title, summary, technique, motif, reference, serial(tags)))
    moment = now(conn)
    for key, level in ((STAR, "citations"), (SAIL, "caption"), (MOSS, "citations")):
        conn.execute(
            "INSERT OR IGNORE INTO guardian_permissions VALUES (?,1,1,?,?,?,?)",
            (key, "CONSENT-" + key, level, moment - 120, moment + 7200),
        )


def demo(conn):
    pass_ = permissions.issue(conn, {"pass_code": "PASS-GUIDE", "gallery": GALLERY, "works": [STAR], "seconds": 900}, "admin")
    body = {"access_pass": pass_["access_pass"], "dialogue": "DIALOGUE-GUIDE"}
    dialogue.begin(conn, body, "viewer")
    first = dialogue.ask(conn, {**body, "question": "纸星绕环的技法和图案", "request_ref": "REQ-GUIDE"}, "viewer")
    issued = evidence.issue(conn, {**body, "packet": "PACKET-GUIDE", "turn": first["turn"]}, "viewer")
    return {"dialogue": first, "viewer_scope": permissions.status(conn, body, "viewer"), "packet": issued}
