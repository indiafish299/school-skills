"""한글(HWPX) 문서 읽기·고치기 — 표준 라이브러리만 씁니다.

명령
  python3 hwpx_edit.py read  <문서.hwpx>                      문단 번호(p1, p2 …)와 글자, 표 칸 위치를 보여 줍니다.
  python3 hwpx_edit.py edit  <문서.hwpx> <결과.hwpx> <고칠것.json>
  python3 hwpx_edit.py check <문서.hwpx>                      zip·XML 이 온전한지 확인합니다.

고칠것.json (목록, 위에서부터 차례로 적용)
  {"find": "용령", "replace": "요령"}              모든 문단에서 바꿉니다(글자 서식은 그대로).
  {"find": "…", "replace": "…", "count": 1}       앞에서부터 한 번만.
  {"para": "p12", "text": "새 문장"}               그 문단의 글자를 통째로 바꿉니다(첫 글자의 서식을 씀).
  {"after": "p12", "text": "새 문단"}              p12 바로 뒤에 같은 모양의 문단을 하나 넣습니다.
                                                    "after" 에 문단 번호 대신 그 문단에 든 글자를 써도 됩니다.
문단 번호는 read 가 보여 주는 번호입니다. edit 한 번 안에서는 처음 read 때의 번호를 그대로 씁니다.

.hwp(옛 한글 형식)는 읽지도 고치지도 않습니다. 한글에서 [다른 이름으로 저장 → 파일 형식: 한글 표준 문서(*.hwpx)]로
저장한 파일을 받으세요.
"""
import sys
sys.dont_write_bytecode = True
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
SECTION_RE = re.compile(r"^Contents/section(\d+)\.xml$")
TOKEN_RE = re.compile(r"<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>|<[^>]*>|[^<]+", re.S)
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


class Stop(Exception):
    pass


# ---------------------------------------------------------------- 아주 작은 XML 위치 트리
class Node:
    __slots__ = ("name", "s", "cs", "ce", "e", "children", "parent", "texts")

    def __init__(self, name, s, cs, parent):
        self.name, self.s, self.cs, self.parent = name, s, cs, parent
        self.ce = self.e = cs
        self.children, self.texts = [], []

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def anc(self, name):
        n = self.parent
        while n is not None and n.name != name:
            n = n.parent
        return n


def parse(doc):
    root = Node("#doc", 0, 0, None)
    cur = root
    for m in TOKEN_RE.finditer(doc):
        tok = m.group(0)
        if tok.startswith("<!--") or tok.startswith("<?") or tok.startswith("<!"):
            continue
        if tok.startswith("</"):
            name = tok[2:-1].strip()
            if cur.name != name:
                raise Stop("XML 짝이 안 맞습니다(%s / %s)" % (name, cur.name))
            cur.ce, cur.e = m.start(), m.end()
            cur = cur.parent
        elif tok.startswith("<"):
            name = re.match(r"<\s*([^\s/>]+)", tok).group(1)
            n = Node(name, m.start(), m.end(), cur)
            cur.children.append(n)
            if not tok.endswith("/>"):
                cur = n
        else:
            cur.texts.append((m.start(), m.end()))
    if cur is not root:
        raise Stop("XML 이 덜 닫혔습니다(%s)" % cur.name)
    root.e = len(doc)
    return root


def prefix_of(doc):
    m = re.search(r'xmlns:([A-Za-z0-9_]+)="' + re.escape(HP_NS) + '"', doc)
    return m.group(1) if m else "hp"


def apply_edits(doc, edits):
    out, last = [], len(doc)
    for s, e, rep in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        if e > last:
            raise Stop("고칠 자리가 겹칩니다(같은 문단을 두 번 고치려 했는지 보세요)")
        out.append(doc[e:last])
        out.append(rep)
        last = s
    out.append(doc[:last])
    return "".join(reversed(out))


def segments(p, P):
    """문단 p 의 글자 토막(표 안 문단은 빼고, hp:t 안 글자만)."""
    segs = []

    def rec(n):
        for c in n.children:
            if c.name == P + ":p":
                continue
            if c.name == P + ":t":
                segs.extend(c.texts)
                continue
            rec(c)
    rec(p)
    segs.sort()
    return segs


def unesc(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def esc(s):
    s = CTRL_RE.sub("", str(s).replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").replace("\n", " "))
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def lineseg_edits(p, P):
    return [(c.s, c.e, "") for c in p.children if c.name == P + ":linesegarray"]


# ---------------------------------------------------------------- 문단 목록
def paragraphs(doc, P, sec):
    """(번호, 노드, 글자, 자리 설명) 목록. 번호는 글자가 있든 없든 문서 순서."""
    root = parse(doc)
    out, tcount = [], 0
    tbl_index = {}
    for n in root.walk():
        if n.name == P + ":tbl":
            tcount += 1
            tbl_index[id(n)] = tcount
        if n.name != P + ":p":
            continue
        segs = segments(n, P)
        text = unesc("".join(doc[s:e] for s, e in segs))
        tc = n.anc(P + ":tc")
        where = "본문"
        if tc is not None:
            tbl = tc.anc(P + ":tbl")
            addr = next((c for c in tc.children if c.name == P + ":cellAddr"), None)
            rc = ""
            if addr is not None:
                tag = doc[addr.s:addr.cs]
                r = re.search(r'rowAddr="(\d+)"', tag)
                c = re.search(r'colAddr="(\d+)"', tag)
                if r and c:
                    rc = " %d행 %d열" % (int(r.group(1)) + 1, int(c.group(1)) + 1)
            where = "표%d%s" % (tbl_index.get(id(tbl), 0), rc)
        out.append((n, text, where))
    return out


def load(path):
    with open(path, "rb") as f:
        head = f.read(8)
    if head == OLE:
        raise Stop("이 파일은 옛 한글 형식(.hwp)입니다. 한글에서 [파일 → 다른 이름으로 저장 → 파일 형식: "
                   "한글 표준 문서(*.hwpx)]로 저장해 다시 올려 주세요.")
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise Stop("hwpx(zip)로 열리지 않습니다. 한글에서 hwpx 로 저장한 파일인지 확인해 주세요.")
    secs = sorted((int(SECTION_RE.match(n).group(1)), n) for n in z.namelist() if SECTION_RE.match(n))
    if not secs:
        raise Stop("Contents/section*.xml 이 없습니다(hwpx 가 아닙니다).")
    return z, [n for _, n in secs]


def decode(raw):
    bom = raw.startswith(b"\xef\xbb\xbf")
    return (raw[3:] if bom else raw).decode("utf-8"), bom


def all_paras(z, secs):
    """번호 p1… 을 문서 전체(구역 순서)로 매긴다."""
    res, k = [], 0
    for si, name in enumerate(secs):
        doc, _ = decode(z.read(name))
        P = prefix_of(doc)
        for n, text, where in paragraphs(doc, P, si):
            k += 1
            res.append(("p%d" % k, si, n.s, text, where))
    return res


# ---------------------------------------------------------------- read
def cmd_read(path):
    z, secs = load(path)
    with z:
        rows = all_paras(z, secs)
    shown = 0
    for pid, si, _, text, where in rows:
        if not text.strip():
            continue
        shown += 1
        print("%-5s [%s] %s" % (pid, where, text))
    print("— 글자가 있는 문단 %d개 / 전체 문단 %d개 (빈 문단 번호는 건너뜀)" % (shown, len(rows)))


# ---------------------------------------------------------------- edit
def find_replace(doc, P, find, rep, limit, report):
    root = parse(doc)
    edits = []
    for p in root.walk():
        if p.name != P + ":p":
            continue
        if limit is not None and report["n"] >= limit:
            break
        segs = segments(p, P)
        if not segs:
            continue
        # 글자 단위 위치표(원문은 XML 이스케이프 상태라 글자 하나가 여러 바이트일 수 있음)
        chars, owner = [], []
        for si, (s, e) in enumerate(segs):
            raw = doc[s:e]
            for m in re.finditer(r"&[a-zA-Z#0-9]+;|.", raw, re.S):
                chars.append(unesc(m.group(0)))
                owner.append((si, m.group(0)))
        text = "".join(chars)
        if find not in text:
            continue
        # 각 글자가 몇 번째 글자 토막에 속하는지로 새 토막 글자를 만든다
        new = [[] for _ in segs]
        i, changed = 0, False
        while i < len(chars):
            if text.startswith(find, i) and (limit is None or report["n"] < limit):
                si = owner[i][0]
                new[si].append(esc(rep))
                i += len(find)
                report["n"] += 1
                changed = True
                continue
            si, rawc = owner[i]
            new[si].append(rawc)
            i += 1
        if changed:
            for si, (s, e) in enumerate(segs):
                r = "".join(new[si])
                if r != doc[s:e]:
                    edits.append((s, e, r))
            edits.extend(lineseg_edits(p, P))
    return apply_edits(doc, edits) if edits else doc


def set_text(doc, p, P, text):
    segs = segments(p, P)
    if not segs:
        # 글자 토막이 없는 빈 문단: 첫 run 안에 hp:t 를 만든다
        run = next((c for c in p.children if c.name == P + ":run"), None)
        if run is None:
            raise Stop("이 문단에는 글자를 넣을 자리가 없습니다(표·그림만 있는 문단).")
        if run.cs == run.e:  # <hp:run .../>
            tag = doc[run.s:run.e]
            new = tag[:-2].rstrip() + "><%s:t>%s</%s:t></%s:run>" % (P, esc(text), P, P)
            return apply_edits(doc, [(run.s, run.e, new)] + lineseg_edits(p, P))
        return apply_edits(doc, [(run.cs, run.cs, "<%s:t>%s</%s:t>" % (P, esc(text), P))] + lineseg_edits(p, P))
    edits = [(segs[0][0], segs[0][1], esc(text))] + [(s, e, "") for s, e in segs[1:]]
    return apply_edits(doc, edits + lineseg_edits(p, P))


def insert_after(doc, p, P, text):
    inner = doc[p.s:p.e]
    for bad in (":tbl", ":pic", ":ctrl", ":secPr", ":colPr", ":container", ":equation"):
        if (P + bad) in inner:
            raise Stop("표·그림·구역 설정이 든 문단 뒤에는 이 방법으로 넣을 수 없습니다. 바로 앞이나 뒤의 보통 문단을 고르세요.")
    sub = parse(inner)
    q = sub.children[0]
    segs = segments(q, P)
    edits = lineseg_edits(q, P)
    if segs:
        edits += [(segs[0][0], segs[0][1], esc(text))] + [(s, e, "") for s, e in segs[1:]]
        clone = apply_edits(inner, edits)
    else:
        clone = set_text(apply_edits(inner, edits), parse(apply_edits(inner, edits)).children[0], P, text)
    clone = re.sub(r'^(<%s:p\b[^>]*?\bid=")\d+(")' % re.escape(P), r"\g<1>0\2", clone, count=1)
    return doc[:p.e] + clone + doc[p.e:]


def cmd_edit(src, dst, spec_path):
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    if isinstance(spec, dict):
        spec = [spec]
    z, secs = load(src)
    with z:
        base = all_paras(z, secs)
        by_id = {pid: (si, pos) for pid, si, pos, _, _ in base}
        docs = {}
        for si, name in enumerate(secs):
            docs[si] = decode(z.read(name))
        log = []
        # 문단 번호로 하는 일은 뒤쪽 문단부터 해야 앞 번호가 흔들리지 않는다 → 위치를 미리 정해 둔다
        def locate(ref):
            if ref in by_id:
                return by_id[ref]
            hits = [(si, pos) for pid, si, pos, text, _ in base if ref in text]
            if not hits:
                raise Stop("'%s' 가 든 문단을 찾지 못했습니다." % ref)
            if len(hits) > 1:
                raise Stop("'%s' 가 든 문단이 %d개입니다. read 의 문단 번호(p…)로 정확히 적어 주세요." % (ref, len(hits)))
            return hits[0]

        pos_jobs = []   # (si, pos, kind, text, 순서)
        for k, item in enumerate(spec):
            if "find" in item:
                continue
            if "para" in item:
                si, pos = locate(item["para"])
                pos_jobs.append((si, pos, "para", item.get("text", ""), k))
            elif "after" in item:
                si, pos = locate(item["after"])
                pos_jobs.append((si, pos, "after", item.get("text", ""), k))
            else:
                raise Stop("알 수 없는 항목입니다: %s" % json.dumps(item, ensure_ascii=False))
        # 같은 구역 안에서는 뒤 위치부터
        for si, pos, kind, text, k in sorted(pos_jobs, key=lambda x: (x[0], x[1], x[4]), reverse=True):
            doc, bom = docs[si]
            P = prefix_of(doc)
            p = next((n for n in parse(doc).walk() if n.name == P + ":p" and n.s == pos), None)
            if p is None:
                raise Stop("문단 위치가 바뀌었습니다. 한 번에 같은 문단을 두 번 고치지 마세요.")
            doc = set_text(doc, p, P, text) if kind == "para" else insert_after(doc, p, P, text)
            docs[si] = (doc, bom)
            log.append("%s %s" % ("문단 바꿈" if kind == "para" else "문단 넣음", spec[k].get("para") or spec[k].get("after")))
        for item in spec:
            if "find" not in item:
                continue
            rep = {"n": 0}
            for si in docs:
                doc, bom = docs[si]
                docs[si] = (find_replace(doc, prefix_of(doc), item["find"], item.get("replace", ""), item.get("count"), rep), bom)
            if rep["n"] == 0:
                log.append("못 찾음: '%s'" % item["find"])
            else:
                log.append("바꿈 %d곳: '%s' → '%s'" % (rep["n"], item["find"], item.get("replace", "")))
        for si in docs:
            parse(docs[si][0])
        tmp = dst + ".part"
        with zipfile.ZipFile(tmp, "w") as zout:
            infos = sorted(z.infolist(), key=lambda i: 0 if i.filename == "mimetype" else 1)
            for info in infos:
                data = z.read(info.filename)
                if info.filename in secs:
                    doc, bom = docs[secs.index(info.filename)]
                    data = (b"\xef\xbb\xbf" if bom else b"") + doc.encode("utf-8")
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.external_attr = info.external_attr
                zi.compress_type = zipfile.ZIP_STORED if info.filename == "mimetype" else zipfile.ZIP_DEFLATED
                zout.writestr(zi, data)
    os.replace(tmp, dst)
    for line in log:
        print(line)
    problems = check(dst)
    print("확인: " + ("이상 없음" if not problems else " / ".join(problems)))
    return 0 if not problems and not any(l.startswith("못 찾음") for l in log) else 1


# ---------------------------------------------------------------- check
def check(path):
    problems = []
    try:
        z, secs = load(path)
    except Stop as e:
        return [str(e)]
    with z:
        names = z.namelist()
        if not names or names[0] != "mimetype":
            problems.append("mimetype 이 맨 앞에 없습니다")
        elif z.getinfo("mimetype").compress_type != zipfile.ZIP_STORED:
            problems.append("mimetype 이 압축돼 있습니다")
        for n in names:
            if n.endswith(".xml") or n.endswith(".hpf"):
                try:
                    ET.fromstring(z.read(n))
                except ET.ParseError as e:
                    problems.append("%s XML 오류: %s" % (n, e))
    return problems


def main(argv):
    if len(argv) < 2 or argv[0] not in ("read", "edit", "check"):
        print(__doc__)
        return 2
    try:
        if argv[0] == "read":
            cmd_read(argv[1])
            return 0
        if argv[0] == "check":
            pr = check(argv[1])
            print("이상 없음" if not pr else "\n".join(pr))
            return 0 if not pr else 1
        if len(argv) != 4:
            print("사용법: hwpx_edit.py edit <문서.hwpx> <결과.hwpx> <고칠것.json>")
            return 2
        return cmd_edit(argv[1], argv[2], argv[3])
    except Stop as e:
        print("멈춤: " + str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
