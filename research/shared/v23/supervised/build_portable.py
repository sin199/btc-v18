"""Bundle the checked V23 live modules, frozen weights and interactive evidence for local opening."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from build_live import build

HOST = 'https://btc-v23-direction.daring-stoat-1533.chatgpt.site/'
MODULES = ('model','direction','d5','ledger','market','app')
LOCAL_MODELS = ('direction','d5','app')
PATTERN = re.compile(r"""^import \{([^}]+)\} from [\'"]\./([a-z0-9]+)\.mjs[\'"];[ \t]*$""",re.M)
DECL = re.compile(r'^export ((?:async )?function|const) (\w+)',re.M)


def literal(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')


def modules(folder):
    # Scope the local fetcher only to model loaders. All market reads remain the
    # original exchange client with HTTPS, no credentials and no cached response.
    available = {}
    for name in MODULES:
        src = (folder/f'{name}.mjs').read_text(encoding='utf8')
        def bind(match):
            spec, source = match.groups()
            imported = {field.strip() for field in spec.split(',')}
            if source not in available or not imported<=available[source]:
                raise ValueError('unsupported import '+match[0])
            return 'const {'+spec+'}=V23.'+source+';'
        src = PATTERN.sub(bind,src)
        keys = [item[1] for item in DECL.findall(src)]
        if (not keys and name!='app') or len(keys)!=len(set(keys)):
            raise ValueError('unexpected module exports')
        available[name] = set(keys)
        src = DECL.sub(r'\1 \2',src).replace('import.meta.url','document.baseURI')
        if re.search(r'^\s*(import|export)\b|</script',src,re.I|re.M):
            raise ValueError('unsupported module syntax')
        if name in LOCAL_MODELS:
            if src.count('document.baseURI')!=1:
                raise ValueError('unknown local artifact reference')
            param, arg = 'fetch','readWeight'
        else:
            param, arg = '',''
        yield ('V23.'+name+'=(function('+param+'){\n'+src+
               '\nreturn {'+','.join(keys)+'};\n})('+arg+');')


def replace(text,before,after):
    if text.count(before)!=1:
        raise ValueError('unexpected template '+before)
    return text.replace(before,after)


def page(folder):
    html = (folder/'index.html').read_text()
    report = (folder/'V23-D5.html').read_text()
    report = replace(report,'<a href="./index.html">返回方向看板 ↗</a>',
                     '<span class="muted">关闭本页可返回方向看板</span>')
    weights = {prefix+key+'.json':(folder/(prefix+key+'.json')).read_bytes().decode('utf8')
               for key in ('okx','bn') for prefix in ('','d1-','d5-')}
    parts = [
        '(()=>{', '"use strict";',
        'const V23=Object.create(null);',
        'const weights='+literal(weights)+';',
        'async function readWeight(url,options) {',
        '  options?.signal?.throwIfAborted?.();',
        '  const key=url.pathname.split("/").pop();',
        '  if (!Object.hasOwn(weights,key) || url.href!==new URL("./"+key,document.baseURI).href)',
        '    throw Error("本地权重路径不符");',
        '  return new Response(weights[key],{headers:{"Content-Type":"application/json"}});',
        '}',
        'const report='+literal(report)+';',
        'const link=URL.createObjectURL(new Blob([report],{type:"text/html;charset=utf-8"}));',
        'for (const el of document.querySelectorAll("[data-replay]")) el.href=link;',
        *modules(folder),
        '})();',
    ]
    script = '\n'.join(parts)
    if '</script' in script.lower():
        raise ValueError('unsafe script terminator')
    css = (folder/'style.css').read_text()
    html = replace(html,'<link rel="stylesheet" href="./style.css">','<style>\n'+css+'\n</style>')
    policy = ("default-src 'none'; connect-src https://www.okx.com https://fapi.binance.com; "
              "script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
    html = replace(html,'<meta charset="utf-8">','<meta charset="utf-8">\n'
                   '<meta name="referrer" content="no-referrer">\n'
                   '<meta http-equiv="Content-Security-Policy" content="'+policy+'">')
    html = replace(html,'<title>V23 · BTC 永续方向与核验</title>','<title>V23 D5 · BTC 方向研究版</title>')
    html = replace(html,'<h1>V23 方向与核验</h1>','<h1>V23 方向研究版</h1>')
    html = replace(html,'<main>','<main>\n<noscript>请在支持 JavaScript 的浏览器中打开本文件。</noscript>')
    html = replace(html,'模拟观察 · 请保持页面在前台','本地研究版 · 实时核验需联网并保持前台')
    html = html.replace('href="./V23-D5.html"','href="#report" data-replay target="_blank" rel="noopener"')
    for path in ('contribute.html','V23-D4.html','V23-training.html'):
        html = replace(html,'href="./'+path+'"','href="'+HOST+path+'" target="_blank" rel="noopener"')
    html = replace(html,'<script type="module" src="./app.mjs"></script>','<script>\n'+script+'\n</script>')
    if 'href="./' in html or '<script src=' in html:
        raise ValueError('unresolved local link')
    return html.encode('utf8')


def bundle(destination, archive=None):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)/'dist'
        build(folder)
        content = page(folder)
        with destination.open('xb') as f:
            f.write(content)
        print(hashlib.sha256(content).hexdigest(),destination.name,len(content))
        if archive:
            # Fixed metadata for identical builds. Source files are UTF-8.
            with ZipFile(archive,'x') as f:
                z = ZipInfo('V23-D5-live.html')
                z.external_attr = 0o100644 << 16
                f.writestr(z,content,compress_type=ZIP_DEFLATED,compresslevel=9)
            with ZipFile(archive) as f:
                if f.read('V23-D5-live.html')!=content or f.testzip():
                    raise ValueError('archive failed round-trip')
            print(hashlib.sha256(archive.read_bytes()).hexdigest(),archive.name)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('destination',type=Path)
    p.add_argument('--zip',type=Path)
    args = p.parse_args()
    bundle(args.destination,args.zip)
