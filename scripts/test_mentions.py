"""종목 이름 찾기 시험: python3 scripts/test_mentions.py"""
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mentions as m  # noqa: E402

NAMES = [("MU", "마이크론"), ("005930.KS", "삼성전자"), ("005380.KS", "현대차"), ("BRK-B", "버크셔 해서웨이"), ("^GSPC", "S&P 500"), ("TLT", "美 장기채 20년+ (TLT)"),
         ("000270.KS", "기아"), ("GC=F", "금"), ("AI", "AI"), ("AMD", "AMD"), ("SCHD", "SCHD"), ("NVDA", "엔비디아"), ("CL=F", "WTI 원유"), ("032500.KS", "케이엠더블유")]
WORDS = ["마이크론", "유니마이크론", "Micron", "MU", "삼성전자우", "삼성전자(파운드리)", "삼성전자가 HBM4를 공급하면", "삼성전자서비스 파업", "현대차·기아", "현대차증권 리포트",
         "버크셔해서웨이", "S&P500", "TLT", "기아 문제가 심각", "금 이자가 올랐다", "금값이 올랐다", "AI 투자", "AMD", "SCHD", "탈엔비디아", "엔비디아는", "국제유가는 내려갈 전망", "KMW 수주", "", "…"]


class Same(unittest.TestCase):
    def test_alias_is_read(self):
        self.assertIn("NVIDIA", m.aliases()["NVDA"])
        self.assertIn("KMW", m.aliases()["032500"])
        self.assertEqual(m.aliases()["BRK-B"], ["버크셔"])

    @unittest.skipUnless(shutil.which("node"), "node가 없어 자바스크립트 쪽과 견주지 못함")
    def test_same_as_javascript(self):
        js = "const M=require(%s),[N,W]=JSON.parse(require('fs').readFileSync(0));console.log(JSON.stringify(N.map(n=>{const k=M.keys(n[0],n[1]);return W.map(w=>[M.tagHit(w,k),M.textHit(w,k)])})))" % json.dumps(m.JS)
        r = subprocess.run(["node", "-e", js], input=json.dumps([NAMES, WORDS]).encode(), capture_output=True, check=True)
        for (sym, name), row in zip(NAMES, json.loads(r.stdout.decode())):
            k = m.keys(sym, name)
            for w, (tag, text) in zip(WORDS, row):
                self.assertEqual((m.tag_hit(w, k), m.text_hit(w, k)), (tag, text), "%s · %s" % (name, w))


if __name__ == "__main__":
    unittest.main()
