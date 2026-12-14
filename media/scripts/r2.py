"""Cloudflare R2 (compatibile S3): caricamento delle creatività e pulizia dei file non più usati.

  python r2.py upload <cartella_media>            carica <id>/<impronta>/<file> (salta manifest e log)
  python r2.py cleanup <manifest.json> [--days 3]  cancella i file di auto vendute o versioni superate,
                                                   solo se più vecchi di N giorni (Meta può ancora averli in cache)
Credenziali dai Secrets: R2_ENDPOINT, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY; bucket in R2_BUCKET.
"""
import json
import mimetypes
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3

BUCKET = os.environ.get("R2_BUCKET", "azzurra-meta-media")


def client():
    return boto3.client("s3", endpoint_url=os.environ["R2_ENDPOINT"], region_name="auto",
                        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
                        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"])


def upload(folder):
    s3, folder = client(), Path(folder)
    files = [p for p in folder.glob("*/*/*") if p.is_file() and p.suffix in (".jpg", ".mp4")]

    def put(p):
        key = p.relative_to(folder).as_posix()
        s3.upload_file(str(p), BUCKET, key, ExtraArgs={
            "ContentType": mimetypes.guess_type(p.name)[0] or "application/octet-stream",
            # il percorso contiene l'impronta: un file non cambia mai, si può tenere in cache per sempre
            "CacheControl": "public, max-age=31536000, immutable"})
        return p.stat().st_size

    with ThreadPoolExecutor(8) as ex:
        size = sum(ex.map(put, files))
    print(f"caricati {len(files)} file, {size / 1e6:.0f} MB")


def cleanup(manifest_path, days=3):
    s3 = client()
    keep = {f"{vid}/{m['fp']}/" for vid, m in json.load(open(manifest_path, encoding="utf-8")).items()
            if not m.get("failed")}
    limit = datetime.now(timezone.utc) - timedelta(days=days)
    old, kept = [], 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        for o in page.get("Contents", []):
            prefix = "/".join(o["Key"].split("/")[:2]) + "/"
            if prefix in keep or o["LastModified"] > limit:
                kept += 1
            else:
                old.append({"Key": o["Key"]})
    for i in range(0, len(old), 1000):
        s3.delete_objects(Bucket=BUCKET, Delete={"Objects": old[i:i + 1000], "Quiet": True})
    print(f"R2: {kept} file tenuti, {len(old)} cancellati")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "upload":
        upload(sys.argv[2])
    elif cmd == "cleanup":
        cleanup(sys.argv[2], int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 3)
