import base64, gzip, textwrap, hashlib, json, os, sys
sys.dont_write_bytecode = True
os.chdir(os.path.dirname(os.path.abspath(__file__)))
def ind(path): return textwrap.indent(open(path).read().rstrip()+"\n", " "*10).rstrip("\n")
t = open("template.tpl.yaml").read()
page = base64.b64encode(gzip.compress(open("../bus-index.html","rb").read(), 9, mtime=0)).decode()
deployid = hashlib.sha1((t[t.index("  Api:"):t.index("  ApiDeployment@@")]+open("app.py").read()).encode()).hexdigest()[:8]
t = t.replace("@@DEPLOYID@@", deployid)
from lambda_code import api_code, data_code as make_data_code
app_code, data_code = api_code(), make_data_code()
dataid = hashlib.sha1(data_code.encode()).hexdigest()[:8]
data_code = textwrap.indent(data_code.rstrip()+"\n", " "*10).rstrip("\n")
app_code = textwrap.indent(app_code.rstrip()+"\n", " "*10).rstrip("\n")
for k, v in {"@@KEYFN@@": ind("keyfn.py"), "@@APPFN@@": app_code, "@@DATAFN@@": data_code, "@@DATAID@@": dataid, "@@PAGEFN@@": ind("pagefn.py"), "@@PAGE@@": page, "@@ICON@@": base64.b64encode(gzip.compress(open("apple-touch-icon.png","rb").read(), 9, mtime=0)).decode()}.items():
    t = t.replace(k, v)
open("../bus-stop-finder.yaml", "w").write(t)
print(len(t.encode()))
