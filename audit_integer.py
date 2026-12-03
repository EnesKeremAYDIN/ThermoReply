"""Bound integer arithmetic for the frozen model without running training."""
import hashlib
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parent


def main():
    path=ROOT/'artifacts/model_int8.h'
    text=path.read_text(encoding='ascii')
    def array(name,width):
        match=re.search(r'\b'+name+r'\[\d+\]\s*=\s*\{(.*?)\};',text,re.S)
        values=[int(x) for x in re.findall(r'-?\d+',match[1])]
        assert len(values)%width==0
        return [values[i:i+width] for i in range(0,len(values),width)]
    def scalar(name):
        return int(re.search(r'\b'+name+r'\s*=\s*(-?\d+)',text)[1])
    def scale(value,multiplier):
        n=value*multiplier
        magnitude=(abs(n)+(1<<19))>>20
        return -magnitude if n<0 else magnitude
    def dot(a,b):
        return sum(x*y for x,y in zip(a,b))
    emb=[[max(-32768,min(32767,scale(x*4096,scalar('embedding_weights_scale'))))
          for x in row] for row in array('embedding_weights',16)]
    wi=array('input_weights',16);wh=array('state_weights',48);wo=array('output_weights',48)
    bi=[x[0] for x in array('input_bias',1)]
    bh=[x[0] for x in array('state_bias',1)]
    bo=[x[0] for x in array('output_bias',1)]
    idots=[[dot(row,e) for e in emb] for row in wi]
    hdots=[sum(map(abs,row))*4096 for row in wh]
    odots=[sum(map(abs,row))*4096 for row in wo]
    ig=[max(abs(scale(x,scalar('input_weights_scale'))+b) for x in row)
        for row,b in zip(idots,bi)]
    hg=[abs(scale(x,scalar('state_weights_scale')))+abs(b) for x,b in zip(hdots,bh)]
    report={'model_header_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'hidden_absolute_bound':4096,'input_dot_abs_bound':max(abs(x) for row in idots for x in row),
            'state_dot_abs_bound':max(hdots),
            'candidate_reset_product_abs_bound':max(hg[96:])*4096,
            'candidate_gate_addition_abs_bound':max(a+b for a,b in zip(ig[96:],hg[96:])),
            'hidden_mix_abs_bound':4096*4096,'output_dot_abs_bound':max(odots),
            'output_score_abs_bound':max(abs(scale(x,scalar('output_weights_scale')))+abs(b) for x,b in zip(odots,bo))}
    report['all_audited_int32_intermediates_fit']=all(
        value<2**31 for key,value in report.items() if key.endswith('_bound'))
    products=[report['input_dot_abs_bound']*scalar('input_weights_scale'),
              max(hdots)*scalar('state_weights_scale'),max(odots)*scalar('output_weights_scale'),
              127*4096*scalar('embedding_weights_scale')]
    report['rescale_int64_product_abs_bound']=max(products)
    report['all_audited_int64_intermediates_fit']=max(products)+(1<<19)<2**63
    assert report['all_audited_int32_intermediates_fit']
    assert report['all_audited_int64_intermediates_fit']
    out=ROOT/'artifacts/integer-range-audit.json'
    out.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
