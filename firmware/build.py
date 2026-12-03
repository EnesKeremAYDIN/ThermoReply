"""Build the pinned LYWSD03MMC firmware in Docker without accessing Bluetooth."""
import argparse
import binascii
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from urllib.request import urlopen

from prepare import prepare, ROOT

TOOL_URL="https://shyboy.oss-cn-shenzhen.aliyuncs.com/readonly/tc32_gcc_v2.0.tar.bz2"
TOOL_SHA="33b854be3e3db3dba4b4dacdda2cd4ea1c94dfd4d562864a095956de7991b430"


def main(args):
    upstream=args.upstream.resolve()
    workspace=upstream.parent
    if not (upstream/'src'/'app.c').is_file() or not (upstream/'src'/'project.mk').is_file():
        raise RuntimeError('The supplied upstream firmware source tree is incomplete.')
    tool=workspace/'toolchain/tc32_gcc_v2.0.tar.bz2'
    tool.parent.mkdir(parents=True,exist_ok=True)
    if not tool.exists():
        with urlopen(TOOL_URL,timeout=60) as response:
            tool.write_bytes(response.read())
    if hashlib.sha256(tool.read_bytes()).hexdigest()!=TOOL_SHA:
        raise RuntimeError('Toolchain archive hash mismatch')
    prepare(upstream)
    if not args.skip_image_build:
        subprocess.run(['docker','build','-t','thermoreply-tc32:local','-f',str(ROOT/'firmware/Dockerfile'),str(ROOT/'firmware')],check=True)
    mount='type=bind,source='+str(workspace)+',target=/work'
    base=['docker','run','--rm','--mount',mount,'-w','/work/'+upstream.name,'thermoreply-tc32:local']
    gcc='/work/toolchain/tc32/bin/tc32-elf-gcc'
    if not (workspace/'toolchain/tc32/bin/tc32-elf-gcc').exists():
        subprocess.run(base+['tar','-xjf','/work/toolchain/tc32_gcc_v2.0.tar.bz2','-C','/work/toolchain'],check=True)
    library=subprocess.check_output(base+[gcc,'-print-libgcc-file-name'],text=True).strip()
    version=subprocess.check_output(base+[gcc,'--version'],text=True).splitlines()[0]
    project=f'thermoreply_{args.clock}'
    flags=f'-DDEVICE_TYPE=DEVICE_LYWSD03MMC -DTHERMOREPLY_CLOCK_HZ={args.clock*1000000}'
    common=[f'PROJECT_NAME={project}',f'POJECT_DEF={flags}',
            'TC32_PATH=/work/toolchain/tc32/bin/',f'LIBS=-llt_8258 {library}']
    log=workspace/f'{project}-build.log'
    with log.open('w',encoding='utf-8') as output:
        subprocess.run(base+['make','clean']+common,stdout=output,stderr=subprocess.STDOUT,check=True)
        subprocess.run(base+['make','-j4','build']+common,stdout=output,stderr=subprocess.STDOUT,check=True)
    binary=upstream/(project+'.bin')
    data=binary.read_bytes()
    assert data[8:12]==b'KNLT'
    assert int.from_bytes(data[24:28],'little')==len(data)<0x20000
    assert (binascii.crc32(data[:-4])^0xffffffff)==int.from_bytes(data[-4:],'little')
    text=log.read_text(encoding='utf-8')
    used=int(re.search(r'Total Used SRAM\s*:\s*(\d+)',text)[1])
    retention=int(re.search(r'Total Used RRAM\s*:\s*(\d+)',text)[1])
    if retention>32768 or used>=65536:
        raise RuntimeError('Static RAM/retention budget exceeded')
    artifacts=ROOT/'artifacts/firmware'
    artifacts.mkdir(parents=True,exist_ok=True)
    name=f'thermoreply_{args.clock}mhz'
    manifest_path=artifacts/(name+'.manifest.json')
    previous=json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    shutil.copyfile(binary,artifacts/(name+'.bin'))
    shutil.copyfile(upstream/'out'/(project+'.elf'),artifacts/(name+'.elf'))
    manifest={'built_at':datetime.now(timezone.utc).isoformat(),'application':'ThermoReply',
              'toolchain':version,'toolchain_archive_sha256':TOOL_SHA,
              'clock_mhz':args.clock,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),
              'static_sram_bytes':used,'retention_and_cache_bytes':retention,
              'main_stack_capacity_bytes':65536-used,'crc_verified':True,'device_tested':False,
              'model_header_sha256':hashlib.sha256((ROOT/'artifacts/model_int8.h').read_bytes()).hexdigest()}
    manifest['firmware_source_sha256']={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
        for name in ('runtime.c','runtime.h','firmware/thermoreply_device.c',
                     'firmware/thermoreply_device.h','firmware/prepare.py')}
    if previous.get('sha256')==manifest['sha256'] and previous.get('device_tested'):
        for key in ('device_tested','device_evidence','exact_int8_token_matches',
                    'device_requests_in_accuracy_and_repeat_run',
                    'observed_stack_canary_untouched_min_bytes',
                    'observed_main_stack_conservative_upper_bound_max_bytes',
                    'literal_diagnosis_strings_in_binary'):
            if key in previous: manifest[key]=previous[key]
    manifest_path.write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    shutil.copyfile(log,artifacts/(name+'.build.log'))
    print(json.dumps(manifest,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--upstream',type=Path,required=True)
    p.add_argument('--clock',type=int,choices=(24,48),default=24)
    p.add_argument('--skip-image-build',action='store_true')
    main(p.parse_args())
