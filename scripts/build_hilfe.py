#!/usr/bin/env python3
"""Erzeugt die Bedienungsanleitung als EINE lange, scrollbare HTML-Seite.

Nutzt DIESELBE Inhaltsquelle wie das GUI-Hilfefenster (gui/hilfe_inhalt.py). Layout im
Stil der Motoranalyse-Anleitung: Sticky-Inhaltsverzeichnis links (position:sticky, auf
schmalen Fenstern oben einklappbar), nummerierte Kapitel mit Sprungmarken, sanftes
Scrollen, aktive Kapitel-Hervorhebung, „nach oben“-Knopf.

Self-contained: Bilder als base64-Data-URIs, kein CDN, keine externen Fonts/Skripte.
Hell/dunkel über prefers-color-scheme, Druck-CSS blendet die Navigation aus.
Bilder werden zuerst in docs/screenshots/ gesucht (Erzeugung:
scripts/make_doc_screenshots.py), danach in einem optionalen Zusatzordner mit älteren
Bildern. Fehlende Bilder ergeben einen sichtbaren Platzhalter „Screenshot folgt“ –
die Seite bricht also nie, weist aber ehrlich auf die Lücke hin.

Nach dem Schreiben prüft sich die Datei selbst (Platzhalter-Reste, externe Ressourcen,
tote Anker, Sticky-TOC) und schlägt bei Verstößen laut fehl (Exitcode 1).

    python3 scripts/build_hilfe.py
"""
import base64
import datetime
import html
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# Suchreihenfolge der Screenshots: Doku-Screenshots zuerst, ältere Bilder als Fallback.
# Der zweite Ordner ist optional – fehlt er, greift nur der erste.
SHOT_ORDNER = [REPO / "docs" / "screenshots", REPO / "video" / "assets" / "screens"]
OUT = REPO / "docs" / "bedienungsanleitung.html"

sys.path.insert(0, str(REPO / "gui"))
import hilfe_inhalt  # noqa: E402

sys.path.insert(0, str(REPO))
try:
    import config
    VERSION = config.APP_VERSION
except Exception:
    VERSION = "1.0.0"

_fehlende_bilder = []


def img_b64(name: str, caption: str) -> str:
    """Bild als base64-<figure>; fehlt es, ein sichtbarer Platzhalter statt Abbruch."""
    for ordner in SHOT_ORDNER:
        p = ordner / name
        if p.exists():
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            cap = f"<figcaption>{html.escape(caption)}</figcaption>" if caption else ""
            return (f'<figure><img alt="{html.escape(caption or name)}" '
                    f'src="data:image/png;base64,{b64}">{cap}</figure>')
    _fehlende_bilder.append(name)
    cap = f"<figcaption>{html.escape(caption)}</figcaption>" if caption else ""
    return (f'<figure><div class="platzhalter">📷 Screenshot folgt'
            f'<span>({html.escape(name)})</span></div>{cap}</figure>')


def deutung_html(text: str) -> str:
    """Deutungs-Box „So liest du das“ – als semantisches <div> mit CSS-Klasse."""
    return (f'<div class="deutung"><span class="deutung-t">💡 So liest du das</span> '
            f'{text}</div>')


def formel_html(ausdruck: str) -> str:
    """Hervorgehobener Formel-/Rechenblock (zentriert, schlichtes Unicode-HTML)."""
    return f'<div class="formel">{ausdruck}</div>'


def _nav_eintrag(sektion: dict) -> str:
    """Sidebar-Zeile mit Nummern-Badge: „3 · Berechnen“ → Badge „3“ + Text „Berechnen“."""
    titel = sektion["titel"]
    if " · " in titel:
        num, rest = titel.split(" · ", 1)
    else:
        num, rest = "", titel
    return (f'<li><a href="#{sektion["id"]}"><span class="num">{html.escape(num)}</span> '
            f'{html.escape(rest)}</a></li>')


def pruefe(doc: str) -> list:
    """Selbstprüfung der fertigen Seite; gibt eine Liste von Fehlertexten zurück."""
    fehler = []
    if "{{" in doc:
        fehler.append("unersetzte Platzhalter ({{…}}) im Dokument")
    # Externe Ressourcen: keinerlei http(s)-Quellen und keine <link>-Tags erlaubt.
    if re.search(r'(?:src|href)\s*=\s*"https?://', doc):
        fehler.append("externe Ressource (src/href auf http…) gefunden")
    if "<link " in doc:
        fehler.append("<link>-Tag gefunden (externe Stylesheets sind verboten)")
    # Alle internen Anker müssen existieren.
    ids = set(re.findall(r'(?:id|name)="([^"]+)"', doc))
    for ziel in set(re.findall(r'href="#([^"]+)"', doc)):
        if ziel not in ids:
            fehler.append(f"toter interner Anker: #{ziel}")
    if "position:sticky" not in doc.replace(" ", ""):
        fehler.append("Sticky-Inhaltsverzeichnis fehlt im CSS (position: sticky)")
    # Ein fehlendes Bild ergibt den Kasten „📷 Screenshot folgt“ – und genau so ein Kasten ist
    # das, was diese Anleitung NIE zeigen darf: Sie geht an den Betriebsleiter. Lieber gar kein
    # Dokument als eines, das sich selbst als unfertig ausweist.
    if 'class="platzhalter"' in doc:
        fehler.append(f"{len(_fehlende_bilder)} Screenshot(s) fehlen – erst "
                      "`python3 scripts/make_doc_screenshots.py` laufen lassen: "
                      + ", ".join(_fehlende_bilder))
    return fehler


def main():
    jetzt = datetime.datetime.now().strftime("%d.%m.%Y")
    # Kapitel 0 (Inhaltsverzeichnis) auslassen: die Sidebar IST das Verzeichnis.
    kapitel = [s for s in hilfe_inhalt.SEKTIONEN if not s.get("toc")]
    nav = "".join(_nav_eintrag(s) for s in kapitel)
    body = "".join(
        f'<section id="{s["id"]}">'
        + hilfe_inhalt.expandiere(s["html"], img_b64, deutung_html, formel_html)
        + "</section>"
        for s in kapitel
    )
    doc = f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OpenTour – Bedienungsanleitung</title>
<style>
  :root {{
    --akz:#2a78d6; --line:#e2e2e2; --code:#f4f6f9; --page:#eceef1; --card:#ffffff;
    --fg:#1a1a1a; --sub:#666666; --side:#f4f6f9; --deut:#eaf2fd; --deut-b:#2a78d6;
    --hin:#eaf2fd; --hin-b:#2a78d6; --warn:#fdf2e4; --warn-b:#e07a3f;
    --head1:#0c1a30; --aktiv:#dcebfd;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --akz:#4c9bef; --line:#2c3342; --code:#161c27; --page:#0d1117; --card:#151b24;
      --fg:#e9edf5; --sub:#9aa7ba; --side:#111722; --deut:#16263b; --deut-b:#3987e5;
      --hin:#16263b; --hin-b:#3987e5; --warn:#33251a; --warn-b:#e07a3f;
      --head1:#e9edf5; --aktiv:#1d3a58;
    }}
  }}
  * {{ box-sizing:border-box; }}
  html {{ scroll-behavior:smooth; }}
  body {{ margin:0; font-family: system-ui,"Noto Sans",Cantarell,Arial,sans-serif;
         color:var(--fg); background:var(--page); line-height:1.65; }}
  a {{ color:var(--akz); }}

  /* ── Layout: Sticky-Sidebar links, Inhalt rechts ── */
  .layout {{ display:flex; align-items:flex-start; }}
  #sidebar {{ position:sticky; top:0; flex:0 0 280px; width:280px; height:100vh;
    overflow-y:auto; background:var(--side); border-right:1px solid var(--line);
    padding:18px 0; }}
  #sidebar .marke {{ padding:0 20px 12px; }}
  #sidebar .marke b {{ font-size:15px; }}
  #sidebar .marke span {{ display:block; color:var(--sub); font-size:12px; margin-top:2px; }}
  #sidebar summary {{ display:none; }}
  #sidebar .titel {{ padding:12px 20px 8px; color:var(--sub); font-size:11px; font-weight:700;
    letter-spacing:1.2px; text-transform:uppercase; border-top:1px solid var(--line); }}
  #sidebar ol {{ list-style:none; margin:0; padding:0 0 24px; }}
  #sidebar li a {{ display:block; padding:6px 20px; color:var(--fg); text-decoration:none;
    font-size:13px; border-left:3px solid transparent; }}
  #sidebar li a .num {{ display:inline-block; min-width:22px; color:var(--akz);
    font-weight:700; }}
  #sidebar li a:hover {{ background:var(--code); border-left-color:var(--akz);
    color:var(--akz); }}
  #sidebar li a.aktiv {{ background:var(--aktiv); border-left-color:var(--akz); }}

  /* ── Inhalt ── */
  main {{ flex:1; min-width:0; max-width:960px; margin:0 auto; background:var(--card);
    min-height:100vh; padding:0 0 60px; box-shadow:0 0 40px rgba(0,0,0,.06); }}
  header {{ background:linear-gradient(135deg,#0c1a30,#1e4fd6); color:#fff; padding:38px 48px; }}
  header h1 {{ margin:0; font-size:30px; }}
  header .sub {{ opacity:.85; margin-top:6px; font-size:14px; }}
  header .intro {{ opacity:.92; margin-top:14px; font-size:15px; max-width:760px; }}
  .inner {{ padding:8px 48px; }}
  h2 {{ margin-top:30px; padding-top:16px; border-top:2px solid var(--line); font-size:23px;
    color:var(--head1); scroll-margin-top:12px; }}
  section:first-of-type h2 {{ border-top:none; }}
  h3 {{ font-size:17px; color:var(--akz); margin-top:24px; scroll-margin-top:12px; }}
  code {{ background:var(--code); padding:2px 6px; border-radius:4px; font-size:.92em; }}
  pre {{ background:var(--code); border:1px solid var(--line); border-radius:8px;
    padding:14px 16px; overflow:auto; font-size:14px; }}
  figure {{ margin:18px 0; }}
  figure img {{ width:100%; border:1px solid var(--line); border-radius:10px;
    box-shadow:0 8px 24px rgba(0,0,0,.12); }}
  figcaption {{ color:var(--sub); font-size:13px; margin-top:8px; text-align:center; }}
  .platzhalter {{ padding:56px 20px; text-align:center; color:var(--sub);
    background:var(--code); border:2px dashed var(--line); border-radius:10px;
    font-size:17px; }}
  .platzhalter span {{ display:block; font-size:13px; margin-top:8px; }}
  table {{ border-collapse:collapse; width:100%; margin:14px 0; }}
  th,td {{ border:1px solid var(--line); padding:9px 12px; text-align:left; vertical-align:top; }}
  th {{ background:var(--code); }}

  /* ── Schritt-für-Schritt-Liste mit Nummern-Badges ── */
  ol.schritte {{ list-style:none; counter-reset:schritt; padding-left:0; }}
  ol.schritte > li {{ counter-increment:schritt; position:relative; padding-left:40px;
    margin-bottom:10px; }}
  ol.schritte > li::before {{ content:counter(schritt); position:absolute; left:0; top:1px;
    width:24px; height:24px; line-height:24px; text-align:center; border-radius:50%;
    background:var(--akz); color:#fff; font-size:13px; font-weight:700; }}

  /* ── Hinweis- und Warn-Boxen ── */
  .hinweis {{ background:var(--hin); border-left:4px solid var(--hin-b);
    border-radius:0 8px 8px 0; padding:12px 16px; margin:16px 0; font-size:14.5px; }}
  .warnung {{ background:var(--warn); border-left:4px solid var(--warn-b);
    border-radius:0 8px 8px 0; padding:12px 16px; margin:16px 0; font-size:14.5px; }}

  /* ── Deutungs-Box „So liest du das“ ── */
  .deutung {{ background:var(--deut); border-left:4px solid var(--deut-b);
    border-radius:0 8px 8px 0; padding:12px 16px; margin:16px 0; font-size:14.5px; }}
  .deutung-t {{ display:block; font-weight:700; color:var(--deut-b); margin-bottom:3px; }}

  /* ── Formel-/Rechenblock (schlichtes Unicode-HTML, kein LaTeX/CDN) ── */
  .formel {{ background:var(--code); border-left:4px solid var(--akz); border-radius:0 6px 6px 0;
    padding:12px 20px; margin:14px 0; text-align:center; font-size:16px; overflow-x:auto; }}

  /* ── Inhaltsverzeichnis-Listen (Anhang A) ── */
  .toc-liste, .mini-toc {{ background:var(--code); border:1px solid var(--line);
    border-radius:10px; padding:14px 30px; }}
  .mini-toc {{ columns:2; }}

  .klein {{ font-size:13px; color:var(--sub); }}
  footer {{ padding:24px 48px; color:var(--sub); font-size:13px; border-top:2px solid var(--line); }}

  /* ── „Nach oben“-Knopf ── */
  #nach-oben {{ position:fixed; bottom:26px; right:26px; width:42px; height:42px;
    border-radius:50%; background:var(--akz); color:#fff; text-align:center;
    line-height:42px; font-size:18px; text-decoration:none;
    box-shadow:0 2px 10px rgba(0,0,0,.35); display:none; }}
  #nach-oben.sichtbar {{ display:block; }}

  /* ── Schmale Fenster: Navigation oben, eingeklappt ── */
  @media (max-width:900px) {{
    .layout {{ display:block; }}
    #sidebar {{ position:static; width:auto; height:auto; border-right:none;
      border-bottom:1px solid var(--line); }}
    #sidebar summary {{ display:list-item; cursor:pointer; padding:4px 20px 8px;
      color:var(--sub); font-size:11px; font-weight:700; letter-spacing:1.2px;
      text-transform:uppercase; }}
    #sidebar .titel {{ display:none; }}
    .inner {{ padding:8px 20px; }}
    header {{ padding:28px 20px; }}
    .mini-toc {{ columns:1; }}
  }}

  /* ── Druck: Navigation aus, Inhalt volle Breite ── */
  @media print {{
    #sidebar, #nach-oben {{ display:none; }}
    body {{ background:#fff; }}
    main {{ box-shadow:none; max-width:none; }}
    figure img {{ box-shadow:none; }}
    .deutung, .formel, .hinweis, .warnung {{ break-inside:avoid; }}
  }}
</style></head>
<body id="seitenanfang">
<div class="layout">
<aside id="sidebar">
  <div class="marke"><b>OpenTour</b><span>Bedienungsanleitung · v{html.escape(VERSION)}</span></div>
  <details id="toc" open>
    <summary>Inhaltsverzeichnis</summary>
    <div class="titel">Inhaltsverzeichnis</div>
    <nav><ol>{nav}</ol></nav>
  </details>
</aside>
<main>
<header>
  <h1>OpenTour – Bedienungsanleitung</h1>
  <div class="sub">Version {html.escape(VERSION)} · Stand {jetzt} · © 2026 MarcelDIY</div>
  <div class="intro">Diese Anleitung folgt Ihrem Arbeitsablauf: Programm starten, das
  <b>Modell verstehen</b>, Daten pflegen, <b>Zusagen festlegen</b>, rechnen – und im Ergebnis
  die <b>Schwachstellen finden</b>, bis hin zum fertigen PDF für den Fahrer. Denn dieses
  Programm liefert nicht einfach einen Plan: Es zeigt Ihnen, <b>was Ihre Zusagen kosten</b>,
  damit Sie entscheiden können. Die Kapitel links (oder oben) springen direkt zur passenden
  Stelle. Wer wenig Zeit hat, liest <b>Kapitel&nbsp;2</b> (das Modell) und
  <b>Kapitel&nbsp;7</b> (die Zeitachse – der Arbeitsplatz); wie die Kennzahlen gerechnet
  werden, steht in Anhang&nbsp;A.</div>
</header>
<div class="inner">
{body}
</div>
<footer>OpenTour · © 2026 MarcelDIY · Alle Rechte vorbehalten.</footer>
</main>
</div>
<a href="#seitenanfang" id="nach-oben" title="Nach oben">↑</a>
<script>
// Alles lokal, kein externes Skript. Drei kleine Komfort-Funktionen:
// 1) Auf breiten Schirmen bleibt das Inhaltsverzeichnis immer offen (Sticky-Sidebar),
//    auf schmalen ist es oben einklappbar.
(function () {{
  var toc = document.getElementById('toc');
  var mq = window.matchMedia('(min-width: 901px)');
  function angleichen() {{ if (mq.matches) toc.open = true; else toc.open = false; }}
  if (mq.addEventListener) mq.addEventListener('change', angleichen);
  angleichen();
}})();
// 2) „Nach oben“-Knopf ab 400 px Scrolltiefe einblenden.
(function () {{
  var knopf = document.getElementById('nach-oben');
  window.addEventListener('scroll', function () {{
    knopf.classList.toggle('sichtbar', window.scrollY > 400);
  }}, {{ passive: true }});
}})();
// 3) Aktuelles Kapitel in der Navigation hervorheben.
(function () {{
  var links = {{}};
  document.querySelectorAll('#sidebar nav a[href^="#"]').forEach(function (a) {{
    links[a.getAttribute('href').slice(1)] = a;
  }});
  var beobachter = new IntersectionObserver(function (eintraege) {{
    eintraege.forEach(function (e) {{
      if (!e.isIntersecting) return;
      Object.keys(links).forEach(function (k) {{ links[k].classList.remove('aktiv'); }});
      var a = links[e.target.id];
      if (a) a.classList.add('aktiv');
    }});
  }}, {{ rootMargin: '0px 0px -75% 0px' }});
  document.querySelectorAll('main section[id]').forEach(function (s) {{
    beobachter.observe(s);
  }});
}})();
</script>
</body></html>"""
    OUT.parent.mkdir(parents=True, exist_ok=True)

    fehler = pruefe(doc)
    if fehler:
        for f in fehler:
            print(f"  ✗ {f}")
        print("FEHLER: Selbstprüfung fehlgeschlagen – Datei NICHT geschrieben.")
        return 1

    OUT.write_text(doc, encoding="utf-8")
    print(f"Bedienungsanleitung geschrieben: {OUT}  ({len(doc)//1024} KB)")
    if _fehlende_bilder:
        print("Fehlende Screenshots (Platzhalter „Screenshot folgt“ eingesetzt):")
        for name in _fehlende_bilder:
            print(f"  - {name}")
        print("  → erzeugen mit: python3 scripts/make_doc_screenshots.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
