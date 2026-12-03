"""Record real BLE model outputs and compare them with the Windows INT8 core.

Windows inference here is a separate test reference, never the BLE client's
answer source. Results are persisted after each completed device request.
"""
import argparse
import asyncio
import ctypes
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import statistics

from ble_client import ThermoReplyBLE
from dataset import examples, fresh_list_pairs, robust_list_pairs
from thermoreply import WindowsModel, prompt_ids, MAX_ANSWER

ROOT = Path(__file__).resolve().parent


def stamp():
    return datetime.now(timezone(timedelta(hours=3))).isoformat()


def cases_for(suite):
    if suite == "smoke":
        return [("result = total / 0", "division by zero"),
                ("result = total / 2", "looks fine"),
                ("items = []\nprint(items[0])", "accessing an empty list"),
                ("items = [4]\nprint(items[0])", "looks fine")]
    if suite == "main":
        return examples("test")
    if suite in ("fresh", "robust"):
        factory = fresh_list_pairs if suite == "fresh" else robust_list_pairs
        return [example for pair in factory() for example in pair]
    if suite == "independent":
        return [(x["code"], x["expected"]) for x in
                json.loads((ROOT/"artifacts/device-independent-test.json").read_text())["cases"]]
    if suite == "repeat":
        return cases_for("smoke") * 5
    raise ValueError(suite)


def summarize(records):
    result = {}
    for suite in sorted({r["suite"] for r in records}):
        rows = [r for r in records if r["suite"] == suite]
        timing = sorted(r["device_compute_us"] for r in rows)
        transport = sorted(r["ble_total_ms"] for r in rows)
        result[suite] = {"count": len(rows),
                         "correct": sum(r["answer"] == r["expected"] for r in rows),
                         "exact_int8_token_matches": sum(r["exact_int8_token_match"] for r in rows),
                         "compute_us_p50": statistics.median(timing),
                         "compute_us_p95": timing[min(len(timing)-1,int(len(timing)*.95))],
                         "ble_ms_p50": statistics.median(transport),
                         "ble_ms_p95": transport[min(len(transport)-1,int(len(transport)*.95))]}
    return result


async def main(args):
    model = WindowsModel()
    suites = args.suites.split(",")
    record = {"started_at": stamp(), "status": "running",
              "model_header_sha256": hashlib.sha256((ROOT/"artifacts/model_int8.h").read_bytes()).hexdigest(),
              "reference": "Windows INT8 C runtime; raw token comparison", "results": []}
    record['host_source_sha256']={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                                  for name in ('ble_client.py','hardware_test.py','thermoreply.py')}
    def save():
        record["summary"] = summarize(record["results"])
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")
    save()
    try:
        async with ThermoReplyBLE(args.address,args.known_address) as device:
            record["device_info"] = device.info
            record["identity"] = {}
            for short, name in (("2a26","firmware"),("2a27","hardware"),("2a28","software")):
                record["identity"][name] = bytes(await device.client.read_gatt_char(
                    "0000"+short+"-0000-1000-8000-00805f9b34fb",use_cached=False)).decode().rstrip("\x00")
            print("Device",json.dumps(device.info),flush=True)
            for suite in suites:
                cases=cases_for(suite)
                for index,(source,expected) in enumerate(cases):
                    ids=prompt_ids(source)
                    input_array=(ctypes.c_uint8*len(ids))(*ids)
                    output_array=(ctypes.c_uint8*MAX_ANSWER)()
                    n=model.generate(input_array,len(ids),output_array,MAX_ANSWER)
                    reference=list(output_array[:n])
                    result=await device.infer(source)
                    result.update(suite=suite,index=index,source=source,expected=expected,
                                  reference_tokens=reference,
                                  exact_int8_token_match=result["answer_tokens"]==reference)
                    record["results"].append(result)
                    save()
                    if not result["exact_int8_token_match"]:
                        raise RuntimeError(f"Device/Windows token mismatch in {suite} case {index}")
                    if (index+1)%10==0 or index==len(cases)-1:
                        print(suite,index+1,"/",len(cases),json.dumps(record["summary"][suite]),flush=True)
            record["status"]="complete"
    except BaseException as error:
        record["status"]="error"
        record["error"]=repr(error)
        raise
    finally:
        record["finished_at"]=stamp()
        save()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--address",required=True)
    p.add_argument("--known-address",action="store_true")
    p.add_argument("--suites",default="smoke,main,fresh,robust,independent,repeat")
    p.add_argument("--output",type=Path,required=True)
    asyncio.run(main(p.parse_args()))
