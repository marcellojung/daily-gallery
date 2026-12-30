"""투자 탭 '내 성과' (8번): 뱅크샐러드 엑셀의 '투자현황' 표를 달마다 기록하고 수익·목표를 계산

- 저장: data/gallery.db (직접 적은 기록이라 이 DB에 둔다. 백업은 이 파일 하나)
    perf_hold   달 × 금융사 × 상품  : 원금·평가금액. 같은 달 엑셀을 다시 넣으면 값만 새로 고침(없던 것은 추가, 파일에서 사라진 것은 지움)
    perf_month  달마다 직접 적는 값  : 실현손익·배당·메모
    perf_goal   달마다 목표 평가금액 : auto(목표 만들기) / manual(직접 고친 달 — 다시 만들어도 그대로)
    perf_index  코스피·S&P500 월말 값 (비교용, 한투)
    perf_log    엑셀을 반영한 기록
- 엑셀은 '투자현황' 표만 읽고 가계부 시트는 열지 않는다. 올린 파일과 비밀번호는 저장하지 않는다.
- 지금까지 번 돈 = 실현손익 + 배당 (아직 팔지 않은 평가손익은 넣지 않는다. 엑셀이 없는 달에 적은 것도 더한다)
- 이 달 손익 = 평가손익 변화 + 실현손익 + 배당.  넣은 돈 = 원금 변화 − 실현손익 (판 돈은 상품 밖으로 나간 것으로 봄)
  월 수익률 = 이 달 손익 ÷ (지난달 평가금액 + 넣은 돈의 절반),  누적 수익률은 월 수익률을 이어 붙인 것(시간가중)
- 화면: invest/perf.js, 요청은 관리 탭과 같은 통로(scripts/admin.py op=perf)라 시세 갱신을 기다리지 않는다.
"""
import base64
import ctypes
import hashlib
import html
import io
import json
import os
import re
import struct
import subprocess
import sys
import time
import zipfile
from datetime import timedelta

import db
import networth
import osdep
from common import DATA_DIR, now_kst

INBOX = os.path.join(DATA_DIR, "banksalad")
MAX_FILE = 25 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS perf_hold (
  ym TEXT NOT NULL, broker TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '',
  principal INTEGER NOT NULL, value INTEGER NOT NULL, src TEXT NOT NULL DEFAULT 'excel', updated_at TEXT NOT NULL,
  PRIMARY KEY (ym, broker, name));
CREATE TABLE IF NOT EXISTS perf_month (
  ym TEXT PRIMARY KEY, realized INTEGER NOT NULL DEFAULT 0, dividend INTEGER NOT NULL DEFAULT 0, memo TEXT NOT NULL DEFAULT '',
  snap_date TEXT, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS perf_goal (
  ym TEXT PRIMARY KEY, value INTEGER NOT NULL, src TEXT NOT NULL DEFAULT 'auto', updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS perf_index (sym TEXT NOT NULL, ym TEXT NOT NULL, c REAL NOT NULL, PRIMARY KEY (sym, ym));
CREATE TABLE IF NOT EXISTS perf_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, ym TEXT NOT NULL, snap_date TEXT, file TEXT,
  added INTEGER, changed INTEGER, same INTEGER, removed INTEGER, value INTEGER);
CREATE TABLE IF NOT EXISTS perf_meta (k TEXT PRIMARY KEY, v TEXT);
"""
TOTAL = re.compile(r"^(총계|합계|총\s*합|소계|계$|총\s*\d+\s*개$)")  # 상품이 아니라 합계 줄
INDEX = {"^KS11": "코스피", "^GSPC": "S&P500"}
_YM = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$").match


class PerfError(ValueError):
    pass


def _con():
    c = db.connect()
    c.executescript(SCHEMA)
    # 이전 버전에서 저장한 0원은 미입력과 구별할 수 없다. 0원이 아닌 기록만 확인된 것으로 둔다.
    with c:
        c.execute("BEGIN IMMEDIATE")
        cols = {r[1] for r in c.execute("PRAGMA table_info(perf_month)")}
        for field in ("realized", "dividend"):
            if field + "_set" not in cols:
                c.execute("ALTER TABLE perf_month ADD COLUMN " + field + "_set INTEGER NOT NULL DEFAULT 0")
                c.execute("UPDATE perf_month SET " + field + "_set=1 WHERE " + field + "<>0")
    return c


def _now():
    return now_kst().isoformat(timespec="seconds")


def _meta(c, k, d=None):
    r = c.execute("SELECT v FROM perf_meta WHERE k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else d


def _set(c, k, v):
    c.execute("INSERT OR REPLACE INTO perf_meta VALUES (?,?)", (k, json.dumps(v, ensure_ascii=False)))


def _won(v, name="금액", neg=False):
    try:
        n = int(round(float(re.sub(r"[,\s원₩]", "", str(v if v not in (None, "") else 0)).replace("−", "-"))))
    except (ValueError, OverflowError):
        raise PerfError("%s은(는) 숫자로 적어 주세요" % name)
    if abs(n) > 10 ** 13 or (n < 0 and not neg):
        raise PerfError("%s을(를) 확인해 주세요" % name)
    return n


def _ym(v):
    if not _YM(str(v or "")):
        raise PerfError("달은 2026-12처럼 적어 주세요")
    return str(v)


def _add(ym, n):
    k = int(ym[:4]) * 12 + int(ym[5:]) - 1 + n
    return "%04d-%02d" % (k // 12, k % 12 + 1)


# ---------------------------------------------------------------- 비밀번호 걸린 엑셀 (ECMA-376 Agile)
def _cfb(data):
    """옛 오피스 묶음 파일(CFB)에서 스트림 꺼내기 → {이름: 바이트}"""
    ss, ms = 1 << struct.unpack_from("<H", data, 30)[0], 1 << struct.unpack_from("<H", data, 32)[0]
    nfat, dir0, cut, mf0 = struct.unpack_from("<I", data, 44)[0], struct.unpack_from("<I", data, 48)[0], struct.unpack_from("<I", data, 56)[0], struct.unpack_from("<I", data, 60)[0]
    dif0, ndif = struct.unpack_from("<II", data, 68)
    sec = lambda n: data[(n + 1) * ss:(n + 2) * ss]  # noqa: E731
    dif = list(struct.unpack_from("<109I", data, 76))
    for _ in range(ndif):
        x = struct.unpack("<%dI" % (ss // 4), sec(dif0))
        dif, dif0 = dif + list(x[:-1]), x[-1]
    fat = []
    for n in [x for x in dif if x < 0xFFFFFFFA][:nfat]:
        fat += struct.unpack("<%dI" % (ss // 4), sec(n))

    def chain(n, table, get):
        out, seen = [], 0
        while n < 0xFFFFFFFA and seen <= len(table):
            out.append(get(n))
            n, seen = table[n], seen + 1
        return b"".join(out)
    d = chain(dir0, fat, sec)
    ents = []
    for i in range(0, len(d) - 127, 128):
        ln = struct.unpack_from("<H", d, i + 64)[0]
        ents.append((d[i:i + max(0, ln - 2)].decode("utf-16-le", "ignore"), d[i + 66], struct.unpack_from("<I", d, i + 116)[0], struct.unpack_from("<Q", d, i + 120)[0]))
    mfat_b = chain(mf0, fat, sec)
    mfat = struct.unpack("<%dI" % (len(mfat_b) // 4), mfat_b)
    root = next((e for e in ents if e[1] == 5), None)
    mini = chain(root[2], fat, sec) if root else b""
    out = {}
    for name, typ, start, size in ents:
        if typ == 2:
            size &= 0xFFFFFFFF if ss == 512 else 0xFFFFFFFFFFFFFFFF
            out[name] = (chain(start, mfat, lambda n: mini[n * ms:(n + 1) * ms]) if size < cut else chain(start, fat, sec))[:size]
    return out


def _aes_cbc(key, iv, data):
    """AES-CBC 풀기(덧붙임 없음). 맥은 시스템 함수, 윈도우는 직접 계산(openssl이 없다), 나머지는 openssl"""
    if sys.platform == "darwin":
        try:
            lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            out, moved = ctypes.create_string_buffer(len(data)), ctypes.c_size_t(0)
            lib.CCCrypt.argtypes = [ctypes.c_uint32] * 3 + [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t,
                                                           ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
            if lib.CCCrypt(1, 0, 0, key, len(key), iv, data, len(data), out, len(data), ctypes.byref(moved)) == 0:
                return out.raw[:moved.value]
        except (OSError, AttributeError):
            pass
    if osdep.WIN:
        return _aes_plain(key, iv, data)
    r = subprocess.run(["openssl", "enc", "-d", "-aes-%d-cbc" % (len(key) * 8), "-nopad", "-K", key.hex(), "-iv", iv.hex()], input=data, capture_output=True)
    if r.returncode != 0:
        raise PerfError("비밀번호 걸린 파일을 풀지 못했어요. 비밀번호를 없앤 엑셀로 올려 주세요")
    return r.stdout


def _aes_tables():
    """AES의 S-box와, 한 바이트를 되돌리는 표 4개 (FIPS 197)"""
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i], log[x] = x, i
        x ^= x << 1  # 3을 곱함
        x ^= 0x11B if x & 0x100 else 0
    exp[255:510] = exp[:255]
    mul = lambda a, b: exp[log[a] + log[b]] if a and b else 0  # noqa: E731
    box, inv = [], [0] * 256
    for v in range(256):
        q = exp[255 - log[v]] if v else 0
        r = 0x63
        for n in range(5):
            r ^= (q << n | q >> (8 - n)) & 0xFF
        box.append(r)
        inv[r] = v
    t0 = [mul(v, 14) << 24 | mul(v, 9) << 16 | mul(v, 13) << 8 | mul(v, 11) for v in inv]
    return box, inv, [[(t >> 8 * n | t << (32 - 8 * n)) & 0xFFFFFFFF for t in t0] for n in range(4)]


def _aes_plain(key, iv, data):
    """AES-CBC 풀기를 파이썬으로 (윈도우용). 몇 MB까지는 몇 초면 된다"""
    if len(key) not in (16, 24, 32) or len(iv) != 16 or len(data) % 16:
        raise PerfError("비밀번호 걸린 파일을 풀지 못했어요. 비밀번호를 없앤 엑셀로 올려 주세요")
    box, inv, (t0, t1, t2, t3) = _aes_tables()
    sub = lambda v: box[v >> 24] << 24 | box[v >> 16 & 255] << 16 | box[v >> 8 & 255] << 8 | box[v & 255]  # noqa: E731
    nk = len(key) // 4
    w, rounds, rcon = list(struct.unpack(">%dI" % nk, key)), nk + 6, 1
    for i in range(nk, 4 * (rounds + 1)):
        t = w[-1]
        if i % nk == 0:
            t = sub((t << 8 | t >> 24) & 0xFFFFFFFF) ^ rcon << 24
            rcon = rcon << 1 ^ (0x11B if rcon & 0x80 else 0)
        elif nk > 6 and i % nk == 4:
            t = sub(t)
        w.append(w[i - nk] ^ t)
    f, z = w[-4:], w[:4]
    mid = [[t0[box[v >> 24]] ^ t1[box[v >> 16 & 255]] ^ t2[box[v >> 8 & 255]] ^ t3[box[v & 255]] for v in w[4 * r:4 * r + 4]] for r in range(rounds - 1, 0, -1)]
    src, out, prev = struct.unpack(">%dI" % (len(data) // 4), data), [], struct.unpack(">4I", iv)
    for i in range(0, len(src), 4):
        cur = src[i:i + 4]
        a, b, c, d = cur[0] ^ f[0], cur[1] ^ f[1], cur[2] ^ f[2], cur[3] ^ f[3]
        for k0, k1, k2, k3 in mid:
            a, b, c, d = (t0[a >> 24] ^ t1[d >> 16 & 255] ^ t2[c >> 8 & 255] ^ t3[b & 255] ^ k0, t0[b >> 24] ^ t1[a >> 16 & 255] ^ t2[d >> 8 & 255] ^ t3[c & 255] ^ k1,
                          t0[c >> 24] ^ t1[b >> 16 & 255] ^ t2[a >> 8 & 255] ^ t3[d & 255] ^ k2, t0[d >> 24] ^ t1[c >> 16 & 255] ^ t2[b >> 8 & 255] ^ t3[a & 255] ^ k3)
        for n, (p, q, r, s) in enumerate(((a, d, c, b), (b, a, d, c), (c, b, a, d), (d, c, b, a))):
            out.append((inv[p >> 24] << 24 | inv[q >> 16 & 255] << 16 | inv[r >> 8 & 255] << 8 | inv[s & 255]) ^ z[n] ^ prev[n])
        prev = cur
    return struct.pack(">%dI" % len(out), *out)


def _decrypt(data, pw):
    st = _cfb(data)
    info, pkg = st.get("EncryptionInfo"), st.get("EncryptedPackage")
    if not info or not pkg:
        raise PerfError("옛 엑셀(.xls)은 읽지 못해요. .xlsx로 저장해서 올려 주세요")
    if struct.unpack_from("<HH", info, 0) != (4, 4):
        raise PerfError("이 방식으로 잠긴 엑셀은 풀지 못해요. 엑셀에서 비밀번호를 없애고 저장한 뒤 올려 주세요")
    if not pw:
        raise PerfError("비밀번호가 걸린 파일이에요. 비밀번호 칸을 채워 주세요")
    x = info[8:].decode("utf-8", "ignore")
    at = lambda tag, k: re.search(r"<(?:\w+:)?%s\b[^>]*?\b%s=\"([^\"]*)\"" % (tag, k), x).group(1)  # noqa: E731
    H = lambda n: getattr(hashlib, n.lower().replace("-", ""))  # noqa: E731
    h, bits, spin = H(at("encryptedKey", "hashAlgorithm")), int(at("encryptedKey", "keyBits")), int(at("encryptedKey", "spinCount"))
    salt = base64.b64decode(at("encryptedKey", "saltValue"))
    if spin > 5000000 or "CBC" not in at("encryptedKey", "cipherChaining"):
        raise PerfError("이 방식으로 잠긴 엑셀은 풀지 못해요. 비밀번호를 없앤 엑셀로 올려 주세요")
    k = h(salt + pw.encode("utf-16-le")).digest()
    for i in range(spin):
        k = h(struct.pack("<I", i) + k).digest()
    fit = lambda b, n: (b + b"\x36" * n)[:n]  # noqa: E731
    dk = lambda blk: fit(h(k + blk).digest(), bits // 8)  # noqa: E731
    val = lambda name, blk: _aes_cbc(dk(blk), fit(salt, 16), base64.b64decode(at("encryptedKey", name)))  # noqa: E731
    vi = val("encryptedVerifierHashInput", b"\xfe\xa7\xd2\x76\x3b\x4b\x9e\x79")
    vh = val("encryptedVerifierHashValue", b"\xd7\xaa\x0f\x6d\x30\x61\x34\x4e")
    n = int(at("encryptedKey", "saltSize"))
    if h(vi[:n]).digest() != vh[:h().digest_size]:
        raise PerfError("비밀번호가 맞지 않아요")
    key = val("encryptedKeyValue", b"\x14\x6e\x0b\xe7\xab\xac\xd0\xd6")[:bits // 8]
    kh, ksalt = H(at("keyData", "hashAlgorithm")), base64.b64decode(at("keyData", "saltValue"))
    size, body, out = struct.unpack_from("<Q", pkg, 0)[0], pkg[8:], []
    for i in range(0, len(body), 4096):
        seg = body[i:i + 4096]
        out.append(_aes_cbc(key, fit(kh(ksalt + struct.pack("<I", i // 4096)).digest(), 16), seg[:len(seg) // 16 * 16]))
    return b"".join(out)[:size]


def _unlock(data, pw):
    """올린 파일 → 엑셀(xlsx) 바이트. 비밀번호 걸린 엑셀과 zip도 푼다"""
    if len(data) > MAX_FILE:
        raise PerfError("파일이 너무 커요 (25MB까지)")
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return _decrypt(data, pw)
    if data[:2] != b"PK":
        raise PerfError("엑셀(.xlsx) 파일이 아니에요")
    z = zipfile.ZipFile(io.BytesIO(data))
    if "xl/workbook.xml" in z.namelist():
        return data
    inner = [i for i in z.infolist() if i.filename.lower().endswith(".xlsx") and not i.filename.startswith("__MACOSX")]
    if not inner:
        raise PerfError("압축 파일 안에 엑셀(.xlsx)이 없어요")
    if inner[0].flag_bits & 1 and not pw:
        raise PerfError("비밀번호가 걸린 파일이에요. 비밀번호 칸을 채워 주세요")
    if inner[0].file_size > MAX_FILE:
        raise PerfError("파일이 너무 커요 (25MB까지)")
    try:
        got = z.read(inner[0], pwd=pw.encode("utf-8") if pw else None)
    except NotImplementedError:
        raise PerfError("이 압축은 앱에서 풀지 못해요. 파인더에서 압축을 푼 엑셀을 올려 주세요")
    except (RuntimeError, zipfile.BadZipFile, ValueError) as e:
        raise PerfError("비밀번호가 맞지 않아요" if inner[0].flag_bits & 1 else "압축을 풀지 못했어요 (%s)" % str(e)[:60])
    return _unlock(got, pw)


# ---------------------------------------------------------------- 엑셀의 '투자현황' 표만 읽기
def _txt(s):
    return html.unescape("".join(re.findall(r"<t(?:\s[^>]*)?>(.*?)</t>", s, re.S))).strip()


def _col(a):
    n = 0
    for ch in a:
        n = n * 26 + ord(ch) - 64
    return n


def _sheets(data):
    """시트를 하나씩 [{열 번호: 글자}]로. 가계부 내역 시트는 열지 않는다"""
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    ss = [_txt(s) for s in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8"), re.S)] if "xl/sharedStrings.xml" in names else []
    rel = {re.search(r'\bId="([^"]+)"', r).group(1): re.search(r'\bTarget="([^"]+)"', r).group(1)
           for r in re.findall(r"<Relationship\s[^>]+>", z.read("xl/_rels/workbook.xml.rels").decode("utf-8"))}
    for s in re.findall(r"<sheet\s[^>]+>", z.read("xl/workbook.xml").decode("utf-8")):
        nm = html.unescape(re.search(r'\bname="([^"]*)"', s).group(1))
        if "가계부" in nm or "내역" in nm:
            continue
        t = rel[re.search(r'\br:id="([^"]+)"', s).group(1)]
        x, rows = z.read(t[1:] if t.startswith("/") else "xl/" + t).decode("utf-8"), []
        for r in re.findall(r"<row\b[^>]*?>(.*?)</row>", x, re.S):
            d = {}
            for m in re.finditer(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
                ref, body = re.search(r'\br="([A-Z]+)\d+"', m.group(1)), m.group(2) or ""
                if not ref:
                    continue
                v = re.search(r"<v>(.*?)</v>", body, re.S)
                v = _txt(body) if "<is>" in body else html.unescape(v.group(1)).strip() if v else ""
                if v and re.search(r'\bt="s"', m.group(1)):
                    v = ss[int(v)]
                if v:
                    d[_col(ref.group(1))] = v
            rows.append(d)
        yield nm, rows


_HEAD = [("kind", ("상품종류", "투자상품종류", "종류", "유형")), ("broker", ("금융사", "금융기관", "증권사", "기관")), ("name", ("상품명", "종목명", "상품")),
         ("principal", ("투자원금", "원금", "매입금액")), ("value", ("평가금액", "평가액", "현재금액"))]


def _table(rows):
    nk = lambda s: re.sub(r"[\s()\[\]·]", "", s)  # noqa: E731
    for i, r in enumerate(rows):
        if not any(re.search(r"투자현황", nk(v)) for v in r.values()):
            continue
        for h in range(i, min(i + 6, len(rows))):
            col = {}
            for key, words in _HEAD:
                c = next((c for w in words for c, v in sorted(rows[h].items()) if nk(v).startswith(w) and c not in col.values()), None)
                if c:
                    col[key] = c
            if "name" in col and "value" in col:
                return h + 1, col
    return None


def _num(v):
    try:
        return float(re.sub(r"[,\s원₩]", "", v or ""))
    except ValueError:
        return None


def read_excel(data, pw=""):
    """→ [{broker, name, kind, principal, value}] (같은 금융사·같은 상품이 여러 줄이면 더함)"""
    raw = _unlock(data, pw)
    found = None
    for _nm, rows in _sheets(raw):
        t = _table(rows)
        if t:
            found = (rows,) + t
            break
    if not found:
        raise PerfError("엑셀에서 '투자현황' 표를 찾지 못했어요. 뱅크샐러드에서 내보낸 파일인지 확인해 주세요")
    rows, start, col = found
    out, kind, broker, blank = {}, "", "", 0
    for r in rows[start:]:
        vals = list(r.values())
        if any(re.match(r"^\d+\s*[.．]\s*\S", v) and "현황" in v for v in vals):
            break  # 다음 표(대출현황 등)
        name, value = r.get(col["name"], ""), _num(r.get(col["value"]))
        if not name and value is None:
            blank += 1
            if blank >= 3:
                break
            continue
        blank = 0
        if TOTAL.match(name) or any(re.match(r"^(총계|합계|총\s*합|소계)", v) for v in vals):
            continue
        kind, broker = r.get(col.get("kind"), "") or kind, r.get(col.get("broker"), "") or broker
        if not name or value is None:
            continue
        p = _num(r.get(col.get("principal")))
        k = (broker or "기타", name)
        o = out.setdefault(k, {"broker": k[0], "name": name, "kind": kind, "principal": 0, "value": 0})
        o["principal"] += int(round(value if p is None else p))
        o["value"] += int(round(value))
    if not out:
        raise PerfError("'투자현황' 표가 비어 있어요. 뱅크샐러드에 증권사를 연결했는지 확인해 주세요")
    return sorted(out.values(), key=lambda o: (o["broker"], -o["value"]))


def _file_date(name, today):
    ds = ["%s-%s-%s" % m for m in re.findall(r"(20\d\d)[-._]?(0[1-9]|1[0-2])[-._]?(0[1-9]|[12]\d|3[01])", name or "")]
    ds = [d for d in ds if d <= today]
    return max(ds) if ds else today


def _diff(c, ym, rows):
    old = {(r["broker"], r["name"]): r for r in c.execute("SELECT * FROM perf_hold WHERE ym=?", (ym,))}
    n = {"added": 0, "changed": 0, "same": 0, "removed": 0}
    for o in rows:
        p = old.get((o["broker"], o["name"]))
        o["st"] = "added" if not p else "same" if (p["principal"], p["value"], p["kind"]) == (o["principal"], o["value"], o["kind"]) else "changed"
        o["was"] = p["value"] if p and o["st"] == "changed" else None
        n[o["st"]] += 1
    now = {(o["broker"], o["name"]) for o in rows}
    gone = [{"broker": k[0], "name": k[1], "value": r["value"]} for k, r in old.items() if r["src"] == "excel" and k not in now]
    n["removed"] = len(gone)
    return n, gone


def parse(req):
    name, today = str(req.get("name") or ""), now_kst().strftime("%Y-%m-%d")
    if req.get("scan"):
        os.makedirs(INBOX, exist_ok=True)
        fs = [os.path.join(INBOX, f) for f in os.listdir(INBOX) if f.lower().endswith((".xlsx", ".zip")) and not f.startswith(("~", "."))]
        if not fs:
            raise PerfError("data/banksalad 폴더에 엑셀이 없어요")
        fp = max(fs, key=os.path.getmtime)
        name = os.path.basename(fp)
        with open(fp, "rb") as f:
            data = f.read(MAX_FILE + 1)
    else:
        data = base64.b64decode(req.get("data") or "")
    rows = read_excel(data, str(req.get("password") or ""))
    date = _file_date(name, today)
    c = _con()
    try:
        ym = date[:7]
        n, gone = _diff(c, ym, rows)
        return {"ok": True, "file": name, "date": date, "ym": ym, "rows": rows, "n": n, "gone": gone, "skip": _meta(c, "skip", [])}
    finally:
        c.close()


def _rows(req):
    out = {}
    for o in req.get("rows") or []:
        b, nm = str(o.get("broker") or "기타").strip()[:60], str(o.get("name") or "").strip()[:120]
        if nm:
            out[(b, nm)] = {"broker": b, "name": nm, "kind": str(o.get("kind") or "")[:40], "principal": _won(o.get("principal"), "원금", True), "value": _won(o.get("value"), "평가금액", True)}
    return list(out.values())


def apply(req):
    ym, rows, skip = _ym(req.get("ym")), _rows(req), [str(x) for x in req.get("skip") or []]
    rows = [o for o in rows if o["broker"] not in skip]
    if not rows:
        raise PerfError("반영할 상품이 없어요")
    if ym > now_kst().strftime("%Y-%m"):
        raise PerfError("아직 오지 않은 달에는 반영할 수 없어요")
    c = _con()
    try:
        n, gone = _diff(c, ym, rows)
        now = _now()
        for o in rows:
            c.execute("INSERT INTO perf_hold (ym,broker,name,kind,principal,value,src,updated_at) VALUES (?,?,?,?,?,?,'excel',?) "
                      "ON CONFLICT(ym,broker,name) DO UPDATE SET kind=excluded.kind, principal=excluded.principal, value=excluded.value, src='excel', "
                      "updated_at=CASE WHEN principal<>excluded.principal OR value<>excluded.value OR kind<>excluded.kind THEN excluded.updated_at ELSE updated_at END",
                      (ym, o["broker"], o["name"], o["kind"], o["principal"], o["value"], now))
        for g in gone:
            c.execute("DELETE FROM perf_hold WHERE ym=? AND broker=? AND name=? AND src='excel'", (ym, g["broker"], g["name"]))
        date = str(req.get("date") or "")[:10]
        date = date if date[:7] == ym else ""
        c.execute("INSERT INTO perf_month (ym,snap_date,updated_at) VALUES (?,?,?) ON CONFLICT(ym) DO UPDATE SET snap_date=excluded.snap_date, updated_at=excluded.updated_at", (ym, date, now))
        c.execute("INSERT INTO perf_log (at,ym,snap_date,file,added,changed,same,removed,value) VALUES (?,?,?,?,?,?,?,?,?)",
                  (now, ym, date, str(req.get("file") or "")[:120], n["added"], n["changed"], n["same"], n["removed"], sum(o["value"] for o in rows)))
        _set(c, "skip", skip)
        c.commit()
        return dict(build(c), n=n)
    finally:
        c.close()


# ---------------------------------------------------------------- 직접 적는 값
def month_save(req):
    ym, c = _ym(req.get("ym")), _con()
    try:
        realized, dividend = [str(req[k]).strip() if req.get(k) is not None else "" for k in ("realized", "dividend")]
        c.execute("""INSERT INTO perf_month (ym,realized,dividend,realized_set,dividend_set,memo,updated_at)
                     VALUES (?,?,?,?,?,?,?) ON CONFLICT(ym) DO UPDATE SET
                     realized=excluded.realized, dividend=excluded.dividend,
                     realized_set=excluded.realized_set, dividend_set=excluded.dividend_set,
                     memo=excluded.memo, updated_at=excluded.updated_at""",
                  (ym, _won(realized, "실현손익", True), _won(dividend, "배당"), int(bool(realized)),
                   int(bool(dividend)), str(req.get("memo") or "").strip()[:500], _now()))
        g = req.get("goal")
        cur = c.execute("SELECT value FROM perf_goal WHERE ym=?", (ym,)).fetchone()
        if g in (None, ""):
            c.execute("DELETE FROM perf_goal WHERE ym=?", (ym,))
        elif not cur or cur[0] != _won(g, "목표"):
            c.execute("INSERT OR REPLACE INTO perf_goal VALUES (?,?,'manual',?)", (ym, _won(g, "목표"), _now()))
        c.commit()
        return build(c)
    finally:
        c.close()


def goals_make(req):
    """시작 금액에서 매달 넣을 돈과 연 수익률로 달마다 목표를 만든다. 직접 고친 달은 그대로"""
    a, b = _ym(req.get("from")), _ym(req.get("to"))
    n = (int(b[:4]) - int(a[:4])) * 12 + int(b[5:]) - int(a[5:])
    if not 1 <= n <= 360:
        raise PerfError("목표 달은 시작 달보다 뒤로, 30년 안에서 정해 주세요")
    v0, dep = _won(req.get("start"), "시작 금액"), _won(req.get("deposit"), "매달 넣을 돈")
    try:
        rate = float(str(req.get("rate") or 0).replace("%", ""))
    except ValueError:
        raise PerfError("연 수익률은 숫자로 적어 주세요")
    if not -50 <= rate <= 100:
        raise PerfError("연 수익률은 −50~100% 사이로 적어 주세요")
    c = _con()
    try:
        now, r, v = _now(), (1 + rate / 100) ** (1 / 12) - 1, float(v0)
        c.execute("DELETE FROM perf_goal WHERE src='auto' AND ym>=?", (a,))
        for k in range(n + 1):
            if k:
                v = v * (1 + r) + dep
            c.execute("INSERT OR IGNORE INTO perf_goal VALUES (?,?,'auto',?)", (_add(a, k), int(round(v)), now))
        _set(c, "plan", {"from": a, "to": b, "start": v0, "deposit": dep, "rate": rate})
        c.commit()
        return build(c)
    finally:
        c.close()


def goals_clear():
    c = _con()
    try:
        c.execute("DELETE FROM perf_goal")
        c.execute("DELETE FROM perf_meta WHERE k='plan'")
        c.commit()
        return build(c)
    finally:
        c.close()


def hold_save(req):
    ym, rows = _ym(req.get("ym")), _rows({"rows": [req]})
    if not rows:
        raise PerfError("상품 이름을 적어 주세요")
    if ym > now_kst().strftime("%Y-%m"):
        raise PerfError("아직 오지 않은 달이에요")
    o, c = rows[0], _con()
    if req.get("principal") in (None, ""):
        o["principal"] = o["value"]
    try:
        c.execute("INSERT OR REPLACE INTO perf_hold (ym,broker,name,kind,principal,value,src,updated_at) VALUES (?,?,?,?,?,?,'manual',?)",
                  (ym, o["broker"], o["name"], o["kind"] or "직접 입력", o["principal"], o["value"], _now()))
        c.commit()
        return build(c)
    finally:
        c.close()


def hold_del(req):
    c = _con()
    try:
        c.execute("DELETE FROM perf_hold WHERE ym=? AND broker=? AND name=?", (_ym(req.get("ym")), str(req.get("broker")), str(req.get("name"))))
        c.commit()
        return build(c)
    finally:
        c.close()


def month_del(req):
    ym, c = _ym(req.get("ym")), _con()
    try:
        c.execute("DELETE FROM perf_hold WHERE ym=?", (ym,))
        c.execute("DELETE FROM perf_month WHERE ym=?", (ym,))
        c.commit()
        return build(c)
    finally:
        c.close()


# ---------------------------------------------------------------- 비교 지수 (월말 값)
def bench():
    """코스피·S&P500 월봉. 첫 기록 전달부터, 6시간에 한 번"""
    c = _con()
    try:
        first = c.execute("SELECT MIN(ym) FROM perf_hold").fetchone()[0]
        have = c.execute("SELECT MIN(ym) FROM perf_index").fetchone()[0]
        if not first or (time.time() - float(_meta(c, "bench_at", 0)) < 6 * 3600 and have and have <= first):
            return build(c)
    finally:
        c.close()
    import kis
    key, secret, _ = kis.credentials()
    got, err = {}, ""
    if not key:
        err = "한투 키가 없어 지수와 비교하지 못해요"
    else:
        k, end = kis.Kis(key, secret), now_kst()
        beg = max("%s01" % _add(first, -1).replace("-", ""), (end - timedelta(days=365 * 8)).strftime("%Y%m%d"))
        rng = {"FID_INPUT_DATE_1": beg, "FID_INPUT_DATE_2": end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "M"}
        try:
            d, _x = k.get("/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice", "FHKUP03500100", dict(rng, FID_COND_MRKT_DIV_CODE="U", FID_INPUT_ISCD="0001"))
            got["^KS11"] = [(r.get("stck_bsop_date"), kis._num(r.get("bstp_nmix_prpr"))) for r in d.get("output2") or []]
            code = kis.resolve_codes(kis.load_master())["^GSPC"][1]
            d, _x = k.get("/uapi/overseas-price/v1/quotations/inquire-daily-chartprice", "FHKST03030100", dict(rng, FID_COND_MRKT_DIV_CODE=kis._div_for("N", code), FID_INPUT_ISCD=code))
            got["^GSPC"] = [(r.get("stck_bsop_date"), kis._num(r.get("ovrs_nmix_prpr"))) for r in d.get("output2") or []]
        except Exception as e:  # noqa: BLE001
            err = "지수를 받지 못했어요 · " + str(e)[:100]
    c = _con()
    try:
        for s, rows in got.items():
            last = {}
            for t, v in sorted((t, v) for t, v in rows if t and v):
                last["%s-%s" % (t[:4], t[4:6])] = v
            c.executemany("INSERT OR REPLACE INTO perf_index VALUES (?,?,?)", [(s, ym, v) for ym, v in last.items()])
        if not err:
            _set(c, "bench_at", time.time())
        _set(c, "bench_err", err)
        c.commit()
        return build(c)
    finally:
        c.close()


# ---------------------------------------------------------------- 계산
def build(c):
    holds = [dict(r) for r in c.execute("SELECT ym,broker,name,kind,principal,value,src FROM perf_hold ORDER BY ym, value DESC")
             if r["value"] or not TOTAL.match(r["name"])]  # 전에 합계 줄까지 읽어 둔 것은 보이지 않게
    extra = {r["ym"]: dict(r) for r in c.execute("SELECT * FROM perf_month")}
    goals = {r["ym"]: (r["value"], r["src"]) for r in c.execute("SELECT * FROM perf_goal ORDER BY ym")}
    idx = {}
    for r in c.execute("SELECT * FROM perf_index"):
        idx.setdefault(r["sym"], {})[r["ym"]] = r["c"]
    P, V = {}, {}
    for h in holds:
        P[h["ym"]] = P.get(h["ym"], 0) + h["principal"]
        V[h["ym"]] = V.get(h["ym"], 0) + h["value"]
    yms, out, prev, twr = sorted(V), [], None, 1.0
    for ym in yms:
        x = extra.get(ym) or {}
        R, D = x.get("realized") or 0, x.get("dividend") or 0
        # 기록을 건너뛴 달에 적은 실현손익·배당도 이번 기록에 포함
        if prev:
            for y in extra:
                if prev < y < ym:
                    R, D = R + (extra[y]["realized"] or 0), D + (extra[y]["dividend"] or 0)
        o = {"ym": ym, "value": V[ym], "principal": P[ym], "unreal": V[ym] - P[ym], "realized": R, "dividend": D,
             "profit": None, "net": None, "ret": None, "twr": 0.0, "gap": 0, "date": x.get("snap_date") or ""}
        if prev:
            o["gap"] = (int(ym[:4]) - int(prev[:4])) * 12 + int(ym[5:]) - int(prev[5:]) - 1
            o["profit"] = (V[ym] - P[ym]) - (V[prev] - P[prev]) + R + D
            o["net"] = P[ym] - P[prev] - R
            base = V[prev] + o["net"] / 2
            if base > 0:
                o["ret"] = round(o["profit"] / base * 100, 2)
                twr *= 1 + o["profit"] / base
            o["twr"] = round((twr - 1) * 100, 2)
        for s, k in (("^KS11", "ks"), ("^GSPC", "sp")):
            a, b, p = idx.get(s, {}).get(yms[0]), idx.get(s, {}).get(ym), idx.get(s, {}).get(prev) if prev else None
            o[k] = round((b / a - 1) * 100, 2) if a and b else None
            o[k + "m"] = round((b / p - 1) * 100, 2) if p and b else None
        out.append(o)
        prev = ym
    earn, cum = [], 0
    for y in sorted(extra):
        R, D = extra[y]["realized"] or 0, extra[y]["dividend"] or 0
        if extra[y]["realized_set"] or extra[y]["dividend_set"]:
            cum += R + D
            earn.append({"ym": y, "realized": R, "dividend": D, "sum": R + D, "cum": cum})
    logs = [dict(r) for r in c.execute("SELECT * FROM perf_log ORDER BY id DESC LIMIT 8")]
    return {"ok": True, "months": out, "earn": earn, "holds": holds, "goals": [{"ym": y, "value": v, "src": s} for y, (v, s) in goals.items()],
            "extra": {y: {"realized": x["realized"] if x["realized_set"] else None,
                          "dividend": x["dividend"] if x["dividend_set"] else None, "memo": x["memo"]} for y, x in extra.items()},
            "nw": networth.view(c, sorted({h["name"] for h in holds})), "plan": _meta(c, "plan"), "logs": logs, "bench_err": _meta(c, "bench_err", "") or "", "now": now_kst().strftime("%Y-%m")}


def handle(req):
    s = req.get("sub") or "view"
    f = {"parse": parse, "apply": apply, "month": month_save, "goals": goals_make, "hold": hold_save, "hold-del": hold_del, "month-del": month_del}.get(s)
    try:
        if f:
            return f(req)
        if s == "goals-clear":
            return goals_clear()
        if s == "bench":
            return bench()
        c = _con()
        try:
            if s.startswith("nw-"):  # 순자산·자산 비중
                networth.handle(c, s, req, _won, PerfError)
            return build(c)
        finally:
            c.close()
    except PerfError as e:
        return {"ok": False, "error": str(e)}
    except (KeyError, IndexError, AttributeError, struct.error, zipfile.BadZipFile, UnicodeDecodeError) as e:
        if s == "parse":
            return {"ok": False, "error": "파일을 읽지 못했어요 (%s). 뱅크샐러드에서 다시 내보내 주세요" % type(e).__name__}
        raise
