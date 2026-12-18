"""Fusionne des réponses Strava « list_activities » dans data.json, au format de l'app.

Usage : python3 outils/maj_strava.py --depuis AAAA-MM-JJ page1.json [page2.json …]

La kiné (enregistrée par la montre en « Entraînement aux poids ») est reconnue par
l'app d'après le programme réel du jour, déplacements compris (depuis le 27/10) :
le script ne renomme plus les séances du mardi et du jeudi matin. Une activité
renommée « Kiné » sur Strava est reprise comme telle.

--depuis est la date de début de la requête Strava : une activité de data.json
datée de ce jour ou après, absente des réponses, a été supprimée sur Strava et
est retirée. Les noms liés à la santé sont neutralisés (dépôt public).
"""
import argparse
import datetime
import json
import pathlib
import re
import zoneinfo

RACINE = pathlib.Path(__file__).resolve().parent.parent
DATA = RACINE / "data.json"
SANTE = re.compile(r"kin[ée]|kin[ée]sith|r[ée][ée]duc|physio|m[ée]decin|douleur|bless", re.I)


def nom(a):
    n = (a.get("name") or "").strip().split("\n")[0].strip()
    t = a.get("sport_type") or ""
    if t == "PhysicalTherapy" or SANTE.search(n):
        return "Kiné"
    if t == "Hike":
        return "Randonnée"
    return n[:80] or t


def salle(a):
    """Type de séance de salle lu dans le titre Strava (seul le type est gardé, pas le titre)."""
    if (a.get("sport_type") or "") not in ("WeightTraining", "Workout"):
        return None
    n = (a.get("name") or "").lower()
    if re.search(r"full\s*body|fullbody|corps entier|sans salle|poids du corps", n):
        return "full"
    if "push" in n:
        return "push"
    if "pull" in n:
        return "pull"
    if re.search(r"jambe|legs|squat|[ée]paule", n):
        return "legs"
    return None


COURSE = re.compile(r"\brun\b|running|\bcourse\b|🏃", re.I)
NAVETTE = re.compile(r"shuttle|navette", re.I)
TOURS = re.compile(r"(\d+)\s*(?:rounds?|tours?|sets?|séries)\b", re.I)
DIST = re.compile(r"(\d{1,2}[ \u202f\u00a0.]\d{3}(?!\d)|\d+(?:[.,]\d+)?)\s*(km|m)\b", re.I)
FOIS = re.compile(r"(\d+)\s*[x×]\s*$", re.I)


# box = HIIT, CrossFit ou HYROX (HybridRacing), quel que soit le type choisi sur la montre (Jules, 03/12)
BOX_T = re.compile(r"^(HighIntensityIntervalTraining|Crossfit|HybridRacing)$|hiit|hyrox|crossfit", re.I)
# Contenu des WOD (Jules, 03/12 : « récupère les descriptions des WOD HYROX et adapte par rapport aux entraînements ») :
# on ne garde que des mouvements connus et des nombres, jamais le texte (dépôt public : les descriptions peuvent
# contenir des prénoms). Ordre important : chaque motif « consomme » son texte (burpee box jumps avant box jumps…).
MOUVEMENTS = [  # (clé, libellé, motif, jambes : True / False, None = machine)
    ("bbj", "burpee broad jumps", r"burpees?\s+broad\s+jumps?", True),
    ("bbox", "burpee box jumps", r"burpees?\s+(?:db\s+)?box\s+(?:jumps?|step\s*overs?)", True),
    ("burpees", "burpees", r"burpees?(?:\s+(?:to\s+)?plate|\s+over\s+(?:the\s+)?row(?:er)?)?", False),
    ("sledpush", "sled push", r"sled\s+push", True),
    ("sledpull", "sled pull", r"sled\s+pull", False),
    ("farmers", "farmers carry", r"farmers?(?:\s+(?:carry|hold))?|port[ée]s?\s+(?:du\s+)?fermier", False),
    ("wallballs", "wall balls", r"wall\s*balls?", True),
    ("fentes", "fentes", r"lunge\w*|fentes?", True),
    ("stepups", "step-ups", r"step[\s-]*ups?", True),
    ("boxjumps", "box jumps", r"box\s+jumps?", True),
    ("thrusters", "thrusters", r"thrusters?", True),
    ("squats", "squats", r"squats?", True),
    ("navettes", "navettes", r"shuttle\s*runs?|navettes?", False),
    ("devil", "devil press", r"devil\s+press", False),
    ("pushpress", "push press", r"push\s+press", False),
    ("floorpress", "floor press", r"floor\s+press", False),
    ("snatch", "snatch", r"snatch\w*", False),
    ("g2o", "ground to overhead", r"ground\s+to\s+overhead", False),
    ("tractions", "tractions", r"pull[\s-]*ups?|tractions?", False),
    ("curls", "curls", r"curls?\b", False),
    ("situps", "sit-ups", r"sit[\s-]*ups?", False),
    ("deadlift", "soulevés de terre", r"deadlifts?|soulev[ée]s?\s+de\s+terre", True),
    ("clean", "cleans", r"(?:power\s+|squat\s+|hang\s+)?cleans?(?:\s*(?:&|and|et)\s*jerks?)?", True),
    ("kbswing", "kettlebell swings", r"(?:kb\s+|kettlebell\s+|russian\s+|american\s+)?swings?", True),
    ("du", "double unders", r"double[\s-]*unders?|single[\s-]*unders?|sauts?\s+[àa]\s+la\s+corde", False),
    ("t2b", "toes to bar", r"toes?[\s-]*to[\s-]*bar|\bt2b\b", False),
    ("hspu", "handstand push-ups", r"handstand\s+push[\s-]*ups?|\bhspu\b", False),
    ("muscleup", "muscle-ups", r"muscle[\s-]*ups?", False),
    ("pompes", "pompes", r"push[\s-]*ups?|pompes?", False),
    ("dips", "dips", r"\bdips?\b", False),
    ("corde", "montées de corde", r"rope\s+climbs?|mont[ée]es?\s+(?:de|à\s+la)\s+corde", False),
    ("wallwalk", "wall walks", r"wall\s*walks?", False),
    ("echo", "Echo Bike", r"echo\s*bike|assault\s*bike|air\s*bike", None),
    ("ski", "SkiErg", r"ski\s*erg|\bski\b", None),
    ("bike", "vélo", r"bike\s*erg|\bbike\b", None),
    ("row", "rameur", r"row\s*erg|\brow\b|rameur", None),
    ("machines", "machines", r"\bmachines?\b|\bergs?\b", None),
]
MOUV_RE = [(k, lib, re.compile(m, re.I), j) for k, lib, m, j in MOUVEMENTS]
SANS_VOLUME = ("sledpush", "sledpull", "navettes")
EN_METRES = ("fentes", "farmers", "bbj")  # mouvements qui se comptent aussi en mètres ; ailleurs « 20m thrusters » = 20 reps
TOTAUX = re.compile(r"^\W*(?:volume\s+total|bilan|total)\b", re.I)
RESULTAT = re.compile(r"^\W*(?:score|r[ée]sultat|ton\s+r[ée]sultat|time\s*:|tc\s*:|r[ée]alis[ée]|dernier\s+tour)", re.I)
SCHEMA = re.compile(r"\((\d+(?:\s*-\s*\d+)+)\)")  # (9-15-21) : reps de chaque mouvement du bloc
TLAB = re.compile(r"^\W*(T\d+(?:\s*(?:&|et|-|/|,)\s*T\d+)*)\s*:", re.I)  # « T1 & T2 : » = 2 tours
SEP = re.compile(r"[/+|;•*→:]|\s[-–—]\s")
NOMBRE = re.compile(r"(\d{1,2}[   ]\d{3}(?!\d)|\d+(?:[.,]\d+)?)\s*(km|m|cal|calories|reps?)?\s*(?:[^\W\d_][\w'’.-]*\s*){0,3}$", re.I)


def _nombre(txt):
    return float(re.sub(r"[   ]", "", txt).replace(",", "."))


def _ligne(ligne, mult, defaut):
    """Mouvements d'une ligne : [(clé, nombre × mult ou None, unité)] et km de course de la ligne (× mult)."""
    masque, trouves = ligne, []
    for k, _, rx, _ in MOUV_RE:
        for m in rx.finditer(masque):
            trouves.append((m.start(), m.end(), k))
        masque = rx.sub(lambda m: " " * len(m.group(0)), masque)
    trouves.sort()
    mouv, fin = [], 0
    for s, e, k in trouves:
        av = SEP.split(ligne[fin:s])[-1]
        sch = re.search(r"(\d+(?:\s*-\s*\d+)+)\s*(?:reps?)?\s*(?:[^\W\d_][\w'’.-]*\s*){0,3}$", av, re.I)
        if sch:  # « 21-15-9 thrusters / pull-ups » : 45 de chaque
            defaut = sum(int(v) for v in re.findall(r"\d+", sch.group(1)))
        n = None if sch else NOMBRE.search(av)
        if k in SANS_VOLUME:
            mouv.append((k, None, ""))
        elif n:
            u = (n.group(2) or "").lower()
            if u in ("m", "km") and k not in EN_METRES and k not in ("ski", "row", "bike", "echo"):
                u = ""
            q = _nombre(n.group(1)) * (1000 if u == "km" else 1) * mult
            mouv.append((k, q, "m" if u in ("m", "km") else ("cal" if u.startswith("cal") else "")))
        else:
            ap = re.match(r"\s*(\d+)\s*[x×]\s*(\d+)", ligne[e:])  # « Back squat 5x5 » = 25 reps
            mouv.append((k, int(ap.group(1)) * int(ap.group(2)) * mult if ap else (defaut * mult if defaut else None), ""))
        fin = e
    km = 0.0
    if not NAVETTE.search(ligne):
        for seg in re.split(r"[+|;•]|\s/\s", ligne):
            if not COURSE.search(seg):
                continue
            for d in DIST.finditer(seg):
                v = _nombre(re.sub(r"[.]", "", d.group(1))) if re.fullmatch(r"\d{1,2}[   .]\d{3}", d.group(1)) else _nombre(d.group(1))
                f = FOIS.search(seg[:d.start()])
                km += (v if d.group(2).lower() == "km" else v / 1000) * (int(f.group(1)) if f else mult)
    return mouv, km


def _analyse(texte):
    lignes = [x.strip() for x in texte.splitlines()]
    i_tot = next((i for i, x in enumerate(lignes) if TOTAUX.search(x)), None)
    prog, tot = (lignes[:i_tot], lignes[i_tot:]) if i_tot is not None else (lignes, [])
    ordre, entrees, km, tours, defaut, vu, tours_avant, tours_vu = [], [], 0.0, 1, None, False, False, False
    for x in prog:
        if not x:
            continue
        if vu and RESULTAT.search(x):
            break
        sl = re.match(r"^\W*(\d+(?:\s*-\s*\d+)+)\s*(?:reps?)?\W*$", x, re.I)  # « 21-15-9 » seul sur sa ligne
        if sl and not vu:
            defaut = sum(int(v) for v in re.findall(r"\d+", sl.group(1)))
            continue
        t = TOURS.search(x)
        if t and not _ligne(x, 1, None)[0] and not COURSE.search(x):
            n = int(t.group(1))
            if vu and not tours_avant:  # « 6 tours – 30 min » écrit après les mouvements : vaut pour tout le WOD
                entrees = [(k, None if q is None else q * n, u) for k, q, u in entrees]
                km *= n
            tours, defaut, tours_avant, tours_vu = n, None, tours_avant or not vu, True
            continue
        s = SCHEMA.search(x)
        if s:
            defaut = sum(int(v) for v in re.findall(r"\d+", s.group(1)))
        lab = TLAB.match(x)
        tours_vu = tours_vu or bool(lab)
        mult = len(re.findall(r"T\d+", lab.group(1), re.I)) if lab else tours
        mouv, k_l = _ligne(x, mult, None if s else defaut)
        vu = vu or bool(mouv) or k_l > 0
        entrees += mouv
        km += k_l
    n_prog, n_tot, km_tot, unites = {}, {}, 0.0, {}
    for k, q, u in entrees:
        if k not in ordre:
            ordre.append(k)
        if u:
            unites.setdefault(k, u)
        if q is not None:
            n_prog[k] = n_prog.get(k, 0) + q
    for x in tot:
        x = TOTAUX.sub("", x)
        if not re.match(r"^[\W_]*\d", x):  # totaux = lignes chiffrées (« * 192 Wall Balls », « 200 cal Erg | … »), pas les commentaires
            continue
        mouv, k_l = _ligne(x, 1, None)
        for k, q, u in mouv:
            if k not in ordre:
                ordre.append(k)
            if u:
                unites[k] = u
            if q is not None:
                n_tot[k] = n_tot.get(k, 0) + q
        km_tot += k_l
    n = {k: n_tot.get(k, n_prog.get(k)) for k in ordre}
    amrap = bool(re.search(r"\bamrap\b", texte, re.I)) and not tours_vu and not tot
    return {"ordre": ordre, "n": n, "u": unites, "km": round(km_tot or km, 1), "amrap": amrap}


def lire_wod(a):
    """Course et contenu d'une box (HIIT, CrossFit, HYROX), lus dans la description Strava (à défaut le titre).
    Course (demande de Jules du 27/10) : chaque segment qui parle de course (run, course, 🏃) avec une distance,
    multipliée par les tours (« 3 tours », « 2 rounds », « × 2 sets », « T1 & T2 : », « 4 × 400 m run »), navettes
    exclues ; une section « Volume total » / « Bilan » fait foi quand elle existe (pas de double compte).
    Renvoie (km ou None, wod ou None) ; wod = {t : résumé, j : charge des jambes 0 / 1 / 2, jt : détail jambes}.
    j = 2 si fentes ≥ 60 (ou en « max »), ou ≥ 150 reps d'autres mouvements de jambes, ou fentes ≥ 30 et autres ≥ 60."""
    if not BOX_T.search(a.get("sport_type") or ""):
        return None, None
    r = None
    for texte in ((a.get("description") or "").strip(), a.get("name") or ""):
        r = _analyse(texte)
        if r["ordre"] or r["km"]:
            break
    km = r["km"] if 0 < r["km"] <= 15 else None
    course = [f"course {km:g} km".replace(".", ",")] if km else []
    if not r["ordre"]:
        return km, ({"t": course[0], "j": 0} if km else None)
    lib = {k: x for k, x, _, _ in MOUVEMENTS}
    jamb = {k for k, _, _, j in MOUVEMENTS if j}
    ergs = {k for k, _, _, j in MOUVEMENTS if j is None}

    def txt(k):
        q, u = r["n"].get(k), r["u"].get(k, "")
        if q is None or k in ergs:
            return lib[k]
        q = int(round(q))
        return f"{q} m de {lib[k]}" if u == "m" else f"{q} {lib[k]}"

    morceaux = course + [txt(k) for k in r["ordre"] if k not in ergs]
    if any(k in ergs for k in r["ordre"]):
        morceaux.append("ergs : " + ", ".join(lib[k] for k in r["ordre"] if k in ergs))
    presents = [k for k in r["ordre"] if k in jamb]
    f_inconnu = "fentes" in presents and r["n"]["fentes"] is None
    f_n = r["n"].get("fentes") or 0
    autres = sum(r["n"][k] or 0 for k in presents if k not in ("fentes", "sledpush"))
    j = 0 if not presents else 2 if (f_inconnu or f_n >= 60 or autres >= 150 or (f_n >= 30 and autres >= 60)) else 1
    w = {"t": ("AMRAP, par tour : " if r["amrap"] else "") + " · ".join(morceaux), "j": j}
    if presents:
        w["jt"] = ", ".join(txt(k) for k in presents)
    return km, w


def km_wod(a):
    """Km courus pendant une box / un WOD (voir lire_wod)."""
    return lire_wod(a)[0]


def item(a):
    s = a.get("summary") or {}
    st = a.get("start_local") or ""
    kb, wod = lire_wod(a)
    return {
        "id": str(a["id"]), "n": nom(a), "t": a.get("sport_type") or "",
        "d": st[:10], "h": st[11:16],
        "km": round((s.get("distance") or 0) / 1000, 2),
        "min": round((s.get("moving_time") or 0) / 60, 1),
        "re": s.get("relative_effort"),
        "s": salle(a),
        **({"kb": kb} if kb else {}),
        **({"wod": wod} if wod else {}),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--depuis", required=True)
    ap.add_argument("pages", nargs="+")
    args = ap.parse_args()

    recus = {}
    for p in args.pages:
        rep = json.loads(pathlib.Path(p).read_text())
        for a in rep.get("activities", []):
            recus[str(a["id"])] = item(a)

    data = json.loads(DATA.read_text())
    avant = {x["id"]: x for x in data["strava"]["items"]}
    nouveaux = [x for i, x in recus.items() if i not in avant]
    supprimes = [x for i, x in avant.items() if x["d"] >= args.depuis and i not in recus]

    fusion = dict(avant)
    for i in [x["id"] for x in supprimes]:
        del fusion[i]
    for i, x in recus.items():
        if i in fusion:
            ancien = fusion[i]["n"]
            # Garde le nom déjà nettoyé, sauf si Jules l'a renommée « Kiné » sur Strava (kiné hors mardi/jeudi),
            # ou si une séance classée kiné porte en fait un titre Push / Pull / Jambes.
            if x["n"] != "Kiné" and not (ancien == "Kiné" and x.get("s")):
                x["n"] = ancien
        fusion[i] = x

    items = sorted(fusion.values(), key=lambda x: (x["d"], x["h"]), reverse=True)
    maj = datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Paris")).strftime("%Y-%m-%dT%H:%M")
    data["strava"]["items"] = items
    data["strava"]["maj"] = maj
    data["maj"] = maj
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")

    print(json.dumps({"maj": maj, "nouveaux": nouveaux, "supprimes": supprimes}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
