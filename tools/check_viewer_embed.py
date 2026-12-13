"""Manual check (needs: pip install playwright; playwright install chromium; python navigation.py with NAV_PORT=5055).
Posts phone poses along a route and verifies the embedded 3D viewer receives the same positions.
Tests state flow only, not how the avatar looks."""
import json, urllib.request, time
from playwright.sync_api import sync_playwright
B="http://localhost:5055"
g=lambda u: json.load(urllib.request.urlopen(B+u))
g("/position?place=F0-101"); g("/phone/start/F2-302?via=stairs&from=F0-101")
poly=g("/navigation")["polyline"]
errs=[]
with sync_playwright() as p:
    b=p.chromium.launch(); pg=b.new_page(viewport={"width":412,"height":500}); pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.goto(B+"/viewer/?embed=1"); pg.wait_for_timeout(2500)
    print("panel hidden:", pg.evaluate("getComputedStyle(document.getElementById('panel')).display"))
    seen=[]
    for k in range(1,len(poly)):
        x,y,f=poly[k]
        g("/phone/pose?x=%.2f&y=%.2f&floor=%d&source=check"%(x,y,f)); pg.wait_for_timeout(1600)
        st=pg.evaluate("window.__viewer.st.position"); seen.append((poly[k],(st['x'],st['y'],st['floor'])))
    pg.screenshot(path="/tmp/viewer.png")
    b.close()
bad=[s for s in seen if abs(s[0][0]-s[1][0])>1.0 or abs(s[0][1]-s[1][1])>1.0 or s[0][2]!=s[1][2]]
print("points",len(seen),"mismatch",bad[:3],"errors",errs)
