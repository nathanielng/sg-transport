import base64, gzip, textwrap, hashlib, json, os, sys
sys.dont_write_bytecode = True
os.chdir(os.path.dirname(os.path.abspath(__file__)))
def ind(path): return textwrap.indent(open(path).read().rstrip()+"\n", " "*10).rstrip("\n")
t = open("template.tpl.yaml").read()
page = base64.b64encode(gzip.compress(open("../bus-index.html","rb").read(), 9, mtime=0)).decode()
deployid = hashlib.sha1((t[t.index("  Api:"):t.index("  ApiDeployment@@")]+open("app.py").read()).encode()).hexdigest()[:8]
t = t.replace("@@DEPLOYID@@", deployid)
# The journey planner needs the MRT and LRT lines and exits, which live in the page: write them into the Lambda code.
os.environ.setdefault("LTA_API_KEY", "")
from app import rail_from_page
app_code = open("app.py").read()
assert app_code.count("\nRAIL = None\n") == 1, "RAIL = None not found in app.py"
rail = json.dumps(rail_from_page(open("../bus-index.html", encoding="utf-8").read()), separators=(",", ":"))
app_code = app_code.replace("\nRAIL = None\n", "\nRAIL = " + rail + "\n")
# The data function fetches LTA's lists with the first part of app.py
MARK = "# ---- end of the part that build.py also puts in the data function\n"
assert app_code.count(MARK) == 1, "end of the shared part not found in app.py"
data_code = open("datafn.py").read().replace("# @@SHARED@@\n", app_code[:app_code.index(MARK)])
dataid = hashlib.sha1(data_code.encode()).hexdigest()[:8]
data_code = textwrap.indent(data_code.rstrip()+"\n", " "*10).rstrip("\n")
app_code = textwrap.indent(app_code.rstrip()+"\n", " "*10).rstrip("\n")
for k, v in {"@@KEYFN@@": ind("keyfn.py"), "@@APPFN@@": app_code, "@@DATAFN@@": data_code, "@@DATAID@@": dataid, "@@PAGEFN@@": ind("pagefn.py"), "@@PAGE@@": page, "@@ICON@@": base64.b64encode(gzip.compress(open("apple-touch-icon.png","rb").read(), 9, mtime=0)).decode()}.items():
    t = t.replace(k, v)
open("../bus-stop-finder.yaml", "w").write(t)
print(len(t.encode()))
