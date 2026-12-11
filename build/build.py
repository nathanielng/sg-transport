import base64, gzip, textwrap, hashlib, os
os.chdir(os.path.dirname(os.path.abspath(__file__)))
def ind(path): return textwrap.indent(open(path).read().rstrip()+"\n", " "*10).rstrip("\n")
t = open("template.tpl.yaml").read()
page = base64.b64encode(gzip.compress(open("../bus-index.html","rb").read(), 9, mtime=0)).decode()
deployid = hashlib.sha1((t[t.index("  Api:"):t.index("  ApiDeployment@@")]+open("app.py").read()).encode()).hexdigest()[:8]
t = t.replace("@@DEPLOYID@@", deployid)
for k, v in {"@@KEYFN@@": ind("keyfn.py"), "@@APPFN@@": ind("app.py"), "@@PAGEFN@@": ind("pagefn.py"), "@@PAGE@@": page, "@@ICON@@": base64.b64encode(gzip.compress(open("apple-touch-icon.png","rb").read(), 9, mtime=0)).decode()}.items():
    t = t.replace(k, v)
open("../bus-stop-finder.yaml", "w").write(t)
print(len(t.encode()))
