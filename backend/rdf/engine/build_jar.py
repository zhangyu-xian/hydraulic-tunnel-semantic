"""Rebuild the local IFCtoRDF 0.4 extension; Python 3 and JDK 11+ (javac).
Use --base-jar to build offline, or fetch the pinned Maven Central artifact.
"""
from pathlib import Path
import argparse, tempfile, subprocess, hashlib, urllib.request, zipfile, os, json
ROOT=Path(__file__).resolve().parent
SHA='f8baefba6cbd258ce4315db3f574e39bbff93c13438c3881af71ae66a19bed87'
URL='https://repo.maven.apache.org/maven2/com/github/pipauwel/IFCtoRDF/0.4/IFCtoRDF-0.4-shaded.jar'
def package(base,classes,out):
    if hashlib.sha256(base.read_bytes()).hexdigest()!=SHA:raise ValueError('Wrong upstream jar SHA-256')
    changes={f.relative_to(classes).as_posix():f for f in classes.rglob('*.class')}
    changes['ifc44.tsv']=ROOT/'schema/ifc44.tsv'
    with zipfile.ZipFile(base) as z,zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as target:
        for name in z.namelist():
            if name not in changes:target.writestr(name,z.read(name))
        for name,p in changes.items():target.write(p,name)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--base-jar',type=Path);args=ap.parse_args()
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td);classes=tmp/'classes';classes.mkdir()
        base=args.base_jar or tmp/'upstream.jar'
        if not args.base_jar:urllib.request.urlretrieve(URL,base)
        if hashlib.sha256(base.read_bytes()).hexdigest()!=SHA:raise ValueError('Incorrect upstream sha256')
        subprocess.run(['javac','--release','8','-encoding','UTF-8','-cp',str(base),'-d',str(classes),*map(str,(ROOT/'src').rglob('*.java'))],check=True)
        output=ROOT/'IFCtoRDF-0.4-IFC4X4.jar'
        package(base,classes,output)
        def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
        manifest={
            'artifact': output.name,
            'jar_sha256': sha(output),
            'upstream_sha256': SHA,
            'source_sha256': {p.relative_to(ROOT).as_posix():sha(p) for p in sorted((ROOT/'src').rglob('*.java'))},
        }
        (ROOT/'IFCtoRDF-0.4-IFC4X4.build.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
        print('Built',output.name,'SHA-256',manifest['jar_sha256'])
