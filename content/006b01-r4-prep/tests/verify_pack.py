from pathlib import Path
import csv,json,hashlib
p=Path(__file__).resolve().parents[1]
def read(n):return list(csv.DictReader((p/'review'/n).open(encoding='utf-8-sig')))
rows=read('content_review_queue.csv'); sites=read('site_launch_queue.csv'); sources=read('source_approval_queue.csv')
summary=json.loads((p/'review/catalog_summary.json').read_text())
assert len(rows)==115==len({(x['kind'],x['existing_id']) for x in rows})
assert len(sites)==8 and len(sources)==5 and len(read('gate_queue.csv'))==6
assert all(not x['approval_ref'] and not x['source_id'] and not x['source_revision'] for x in rows)
assert all(x['gate']=='BLOCKED_R3A_AND_SOURCE' and not x['approval_ref'] for x in sites)
assert all(x['status']=='BLOCKED_REAL_SOURCE' and not x['approved_origin'] for x in sources)
assert not summary['dangling_refs'] and not summary['course_module_hours_mismatches'] and not summary['program_course_hours_mismatches']
assert summary['course_hours']==634 and summary['module_count']==236 and summary['source_bound_courses']==summary['source_bound_programs']==summary['public_work_samples']==0
assert summary['pilot_unique_courses']==len({c for s in sites for c in s['required_course_refs'].split(';')})==24
for line in (p/'SHA256SUMS').read_text().splitlines():
 h,f=line.split('  ',1);assert hashlib.sha256((p/f).read_bytes()).hexdigest()==h
print('PASS: 115 review objects; 8 sites; 5 source approvals; 6 gates; no approval or imported data; SHA256')
