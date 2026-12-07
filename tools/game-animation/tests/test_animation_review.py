import json,sys,tempfile,unittest
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import unquote
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import build_animation_review as r
class Links(HTMLParser):
 def __init__(self):super().__init__();self.paths=[]
 def handle_starttag(self,tag,attrs):
  for key,value in attrs:
   if key in ('src','href'):self.paths.append(unquote(value))
class ReviewTests(unittest.TestCase):
 def test_real_production_review(self):
  path=r.build();parser=Links();parser.feed(path.read_text())
  self.assertGreater(len(parser.paths),10)
  for p in parser.paths:self.assertTrue((path.parent/p).is_file(),p)
  self.assertIn('Continuous sequence',path.read_text())
  self.assertIn('unsplit source clip',path.read_text())
  self.assertIn('REVIEW_REQUIRED',path.read_text())
 def test_original_css_reused(self):
  import re
  original=(r.DEFAULT/'comparison-20261206/walk-family-review.html').read_text()
  review=r.build().read_text()
  self.assertEqual(re.search(r'<style>(.*?)</style>',original)[1],re.search(r'<style>(.*?)</style>',review)[1])
