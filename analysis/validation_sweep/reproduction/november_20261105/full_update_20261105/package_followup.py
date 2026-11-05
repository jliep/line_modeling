from pathlib import Path
import json,hashlib
from pypdf import PdfReader,PdfWriter
from PIL import Image,ImageDraw
H=Path(__file__).resolve().parent;O=H/'followup_figures';order=json.loads((O/'figure_order.json').read_text());w=PdfWriter()
for r in order:w.append(r['path'],outline_item=r['name'])
p=H/'output/pdf/09_model_prediction_correlations.pdf';w.append(str(p),outline_item='Correlations: common 0-1scale')
with (O/'FOLLOWUP_FIGURES.pdf').open('wb') as f:w.write(f)
notes=(H/'followup_notes.txt').read_text()
(O/'INTERPRETATION.txt').write_text(notes)
inputs=[H/'complete_case/human_fits.csv',H/'complete_case/paired_contrasts.csv',H/'ordinal_followup/direct_predictive_contrasts.csv',H/'ordinal_followup/ordinal_coefficients_common_fold.csv']
(O/'manifest.json').write_text(json.dumps(dict(pdf_pages=len(PdfReader(O/'FOLLOWUP_FIGURES.pdf').pages),
 inputs={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},
 outputs={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in O.iterdir() if p.is_file() and p.name!='manifest.json'},
 correlation_scale=[0,1],simulation_code_changed=False),indent=2)+'\n')
thumbs=[]
for p in sorted(O.glob('*.png')):
 im=Image.open(p).convert('RGB');im.thumbnail((700,420));tile=Image.new('RGB',(720,450),'white');tile.paste(im,((720-im.width)//2,8));ImageDraw.Draw(tile).text((10,431),p.stem,fill='black');thumbs.append(tile)
contact=Image.new('RGB',(1440,450*((len(thumbs)+1)//2)),'#dce1e5')
for i,t in enumerate(thumbs):contact.paste(t,((i%2)*720,(i//2)*450))
contact.save(H/'tmp/pdfs/followup_contact.png')
print('FollowupPDF',len(PdfReader(O/'FOLLOWUP_FIGURES.pdf').pages),'pages')
