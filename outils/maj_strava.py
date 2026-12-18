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
import math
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
DIST = re.compile(r"(\d{1,2}[ \u202f\u00a0.]\d{3}(?!\d)|\d+(?:[.,]\d+)?)\s*(km|m)\b", re.I)
FOIS = re.compile(r"(\d+)\s*[x×]\s*$", re.I)

# box = HIIT, CrossFit ou HYROX (HybridRacing), quel que soit le type choisi sur la montre (Jules, 03/12)
BOX_T = re.compile(r"^(HighIntensityIntervalTraining|Crossfit|HybridRacing)$|hiit|hyrox|crossfit", re.I)
# Contenu des WOD (v60, 18/12 — Jules : « dans l'analyse des WOD tu comptes mal les reps, lis juste les infos du
# WOD »). On ne recompte plus rien : le WOD est recopié ligne par ligne, tel qu'il est écrit (structure, reps,
# charges, distances, score) ; l'app le regroupe par bloc pour l'afficher. Dépôt public : seuls les nombres et les
# mots d'un vocabulaire WOD sont gardés (un prénom saute) ; une ligne de commentaire ou qui parle de santé est retirée.
# Deux lectures restent, sans multiplier les reps : la course (km) et la charge des jambes (j). L'app fait la même
# lecture pour les WOD saisis à la main (index.html, lireWod) : garder les deux identiques.
# Mouvements : ordre important, chaque motif « consomme » son texte (burpee box jumps avant box jumps…).
MOUVEMENTS = [  # (clé, libellé, motif, jambes : True / False, None = machine)
    ("bbj", "burpee broad jumps", r"burpees?\s+broad\s+jumps?", True),
    ("bbox", "burpee box jumps", r"burpees?\s+(?:db\s+)?box\s+(?:jumps?|step\s*overs?)", True),
    ("burpees", "burpees", r"burpees?(?:\s+(?:to\s+)?plate|\s+over\s+(?:the\s+)?(?:row(?:er)?|bar))?", False),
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
    ("row", "rameur", r"row\s*erg|\brow(?:ing)?\b|rameur", None),
    ("machines", "machines", r"\bmachines?\b|\bergs?\b|\bcal(?:ories?|s)?\b", None),
]
MOUV_RE = [(k, lib, re.compile(m, re.I), j) for k, lib, m, j in MOUVEMENTS]
FORCE_J = ("squats", "deadlift", "clean")  # force lourde des jambes : RM ou ≥ 80 kg

# ---- Nettoyage d'une ligne (puces, émojis, espaces) : même chose côté app (wodPropre) ----
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u2300-\u23FF\u2500-\u25FF]")
PUCE = re.compile(r"^(?:[*•·▪◦‣⁃>]|[-–—](?=\s))+\s*")


def lignes_wod(texte):
    """Lignes du WOD, nettoyées (puces, émojis), une puce en milieu de ligne (« a • b • c ») = une ligne chacune."""
    out = []
    for x in (texte or "").replace("\r", "").split("\n"):
        for y in re.split(r"\s+[•*]\s+", x):
            y = EMOJI.sub("", y)
            y = PUCE.sub("", y.strip())
            y = re.sub(r"[ \t\u00a0\u202f]+", " ", y).strip()
            if re.search(r"[^\W_]", y):
                out.append(y)
    return out


# ---- Classes de lignes (même chose côté app : wodClasse) ----
TOTAUX = re.compile(r"^(?:volume\s+total|bilan|total)\b", re.I)
SCORE = re.compile(r"^(?:score|r[ée]sultat|ton\s+r[ée]sultat|r[ée]alis[ée]|time\s*:|temps\b|dur[ée]e|objectif|p[ée]nalit|\d+\s*rm\s+du\s+jour|dernier\s+tour|record|pr\b)", re.I)
REPOS = re.compile(r"^(?:\d+(?:[.,]\d+)?\s*(?:['’′´]|min\b|mn\b|s\b|sec\b)\s*(?:de\s+)?)?(?:rest|repos|pause|r[ée]cup)\b", re.I)
FORMAT = re.compile(r"\b(?:amrap|e\d+mom|emom|for\s+time|every|chipper|tabata|blocs?|blocks?|part(?:ie)?|strength|cash[\s-]*(?:in|out)|then|puis|team|duo|tc|time\s*cap|rounds?|tours?|sets?|s[ée]ries?|on\s*/\s*\d|off)\b", re.I)
LETTRE = re.compile(r"^[A-H](?:\s*[—–:.\-]|\s*$)")
MINUTE = re.compile(r"^min(?:ute)?\s*\d+\s*:", re.I)
AU_TOTAL = re.compile(r"\b(?:au\s+total|en\s+tout)\b", re.I)
LABEL = re.compile(r"^(?:bloc|block|part(?:ie)?|round|tour|set|s[ée]rie)\s*\d+\b", re.I)


def classe(x):
    if TOTAUX.match(x):
        return "tot"
    if SCORE.match(x) or AU_TOTAL.search(x):
        return "score"
    if MINUTE.match(x):
        return "mv"
    if REPOS.match(x):
        return "repos"
    if LABEL.match(x) or (re.search(r":\s*$", x) and not re.search(r"\d", x)):  # « Wall Balls : »
        return "tete"
    if any(rx.search(x) for _, _, rx, _ in MOUV_RE) or (COURSE.search(x) and DIST.search(x)):
        return "mv"
    if FORMAT.search(x) or LETTRE.match(x) or re.search(r"\b(?:round|tour|set|bloc|block|part(?:ie)?)\s*\d+\b", x, re.I):
        return "tete"
    if re.match(r"^\d", x):
        return "mv"
    return "autre"


# ---- Course écrite (km) : distance × tours écrits ----
TOURS_N = re.compile(r"(\d+)\s*(?:rounds?|tours?|sets?|s[ée]ries?|blocs?|blocks?)\b", re.I)
FOIS_N = re.compile(r"[x×]\s*(\d+)\b", re.I)
LABEL_N = re.compile(r"\b(?:rounds?|tours?|sets?|blocs?|blocks?|part(?:ie)?)\s*\d+\b", re.I)
TOURS_SEUL = re.compile(r"^(?:[A-H]\s*[—–:.\-]\s*|then\s+|puis\s+|ensuite\s+)?(\d+)\s*(?:rounds?|tours?|sets?|s[ée]ries?)\b", re.I)
TLAB = re.compile(r"^(T\d+(?:\s*(?:&|et|-|/|,)\s*T\d+)*)\s*:", re.I)
AUTRE_FORMAT = re.compile(r"\b(?:amrap|e\d+mom|emom|for\s+time|every|chipper|tabata|blocs?|blocks?|part(?:ie)?|tc|time\s*cap)\b", re.I)


def _r1(v):
    return math.floor(v * 10 + 0.5) / 10  # arrondi au dixième comme l'app (Math.round)


def _nb(t):
    return float(re.sub(r"[ \u202f\u00a0]", "", t).replace(",", "."))


def course_ligne(x):
    """Km de course écrits sur une ligne (« 4 × 400 m run » = 1,6), navettes exclues, sans les tours."""
    if NAVETTE.search(x):
        return 0.0
    km = 0.0
    for seg in re.split(r"[+|;•]|\s/\s", x):
        if not COURSE.search(seg):
            continue
        for d in DIST.finditer(seg):
            v = _nb(d.group(1).replace(".", "")) if re.fullmatch(r"\d{1,2}[ \u202f\u00a0.]\d{3}", d.group(1)) else _nb(d.group(1))
            f = FOIS.search(seg[:d.start()])
            km += (v if d.group(2).lower() == "km" else v / 1000) * (int(f.group(1)) if f else 1)
    return km


def _tours(x):
    if re.search(r"amrap", x, re.I):
        return None  # AMRAP : les tours viennent du score
    m = TOURS_N.search(x) or FOIS_N.search(x)
    return int(m.group(1)) if m else None


def course_wod(L, C):
    """(km comptés, km par tour d'AMRAP sans score) d'après les lignes L et leurs classes C."""
    i_tot = next((i for i, c in enumerate(C) if c == "tot"), len(L))
    km_tot = sum(course_ligne(x) for x in L[i_tot:])
    if km_tot > 0:
        return _r1(km_tot), 0.0
    blocs, fixe = [], 0.0
    st = {"base": 1, "sous": 1, "amrap": False, "vu": False, "km": 0.0, "mv": False}

    def fermer():
        if st["km"] > 0:
            blocs.append((st["km"], None if st["amrap"] and not st["vu"] else st["base"] * st["sous"]))
        st["km"], st["mv"] = 0.0, False

    for i in range(i_tot):
        x, c = L[i], C[i]
        suiv = next((C[j] for j in range(i + 1, i_tot) if C[j] != "autre"), None)
        if c == "tete":
            t = TOURS_SEUL.match(x)
            if t and not AUTRE_FORMAT.search(x):  # « 3 rounds : », « Then 5 rounds », « A — 5 rounds », « 6 tours – 30 min »
                n = int(t.group(1))
                if st["mv"] and suiv != "mv":  # écrit après les mouvements : vaut pour le bloc
                    if st["sous"] == 1:
                        st["sous"] = n
                    st["vu"] = True
                    continue
                if st["mv"]:
                    fermer()
                st["sous"], st["vu"] = n, True
                continue
            if LETTRE.match(x) and not AUTRE_FORMAT.search(x):  # « A : », « B » : sous-bloc, mêmes tours
                if st["mv"]:
                    fermer()
                continue
            if st["mv"]:
                fermer()
                st.update(base=1, sous=1, amrap=False, vu=False)
            if re.search(r"amrap", x, re.I):
                st["amrap"], st["vu"] = True, False
            if LABEL_N.search(x):
                st["base"] = 1
            n = _tours(x)
            if n:
                st["base"] *= n
            continue
        if c == "score":
            m = TOURS_N.search(x)
            if m and st["amrap"] and not st["vu"]:
                st["sous"], st["vu"] = int(m.group(1)), True
            continue
        if c != "mv":
            continue
        k = course_ligne(x)
        lab = TLAB.match(x)
        if lab:
            fixe += k * len(re.findall(r"T\d+", lab.group(1), re.I))
        else:
            st["km"] += k
        st["mv"] = True
    fermer()
    km = fixe + sum(k * m for k, m in blocs if m)
    kq = sum(k for k, m in blocs if m is None)
    return _r1(km), _r1(kq)


# ---- Jambes (j) : sans recompter, d'après ce qui est écrit ----
SEP = re.compile(r"[/+|;•*→:,]|\s[-–—]\s")
SCHEMA = re.compile(r"\(?\b(\d+(?:\s*-\s*\d+){2,})\b\)?")  # (9-15-21), 21-15-9 : reps de chaque mouvement
NOMBRE = re.compile(r"(\d{1,2}[ \u202f\u00a0]\d{3}(?!\d)|\d+(?:[.,]\d+)?)\s*(km|m|cal|calories|reps?)?\s*(?:[^\W\d_][\w'’.-]*\s*){0,3}$", re.I)


def jambes(L, C):
    """(j, mouvements de jambes) : 0 aucun, 1 un peu, 2 WOD chargé en jambes (fentes + autre mouvement de jambes,
    ≥ 60 reps de jambes écrites dans le WOD, sans multiplier par les tours, ou force lourde : RM ou ≥ 80 kg en
    squat, soulevé de terre, clean). Reps d'un schéma écrit (« (9-15-21) », « 21-15-9 ») : leur somme."""
    i_tot = next((i for i, c in enumerate(C) if c == "tot"), len(L))
    pres, reps, lourd, schema, force = [], 0.0, False, 0, False
    for x, c in zip(L[:i_tot], C[:i_tot]):
        sch = SCHEMA.search(x)
        if c == "tete":
            schema, force = (sum(int(v) for v in re.findall(r"\d+", sch.group(1))) if sch else 0), False
            continue
        if c != "mv":
            continue
        if sch and not any(rx.search(x) for _, _, rx, _ in MOUV_RE):
            schema = sum(int(v) for v in re.findall(r"\d+", sch.group(1)))
            continue
        kgs = [_nb(v) for v in re.findall(r"(\d+(?:[.,]\d+)?)\s*kg", x, re.I)]
        masque, tr = x, []
        for k, _, rx, j in MOUV_RE:
            for m in rx.finditer(masque):
                tr.append((m.start(), m.end(), k, j))
            masque = rx.sub(lambda m: " " * len(m.group(0)), masque)
        tr.sort()
        if not tr and force and any(v >= 80 for v in kgs):  # « Back squat » puis « 3 × 110 kg »
            lourd = True
        fin = 0
        for s, e, k, j in tr:
            if j:
                if k not in pres:
                    pres.append(k)
                av = SEP.split(x[fin:s])[-1]
                n = NOMBRE.search(av)
                u = (n.group(2) or "").lower() if n else ""
                if n and k != "sledpush" and u not in ("cal", "calories", "km") and (u != "m" or k == "fentes"):
                    reps += _nb(n.group(1))
                elif not n and schema:
                    reps += schema
                if k in FORCE_J:
                    force = True
                    if re.search(r"\brm\b", x, re.I) or any(v >= 80 for v in kgs):
                        lourd = True
            fin = e
    if not pres:
        return 0, []
    j = 2 if lourd or reps >= 60 or ("fentes" in pres and len(pres) >= 2) else 1
    return j, pres


# ---- Vocabulaire (dépôt public : un mot hors vocabulaire saute) ----
VOCAB = set("""
amrap emom mom e2mom e3mom e4mom every for time cap tc rounds round tours tour sets set séries série serie series
bloc blocs block blocks part partie cash in out then puis ensuite rest repos pause récup récupération recup on off
work min minute minutes mn sec seconde secondes max maximum chipper tabata ladder échelle pyramide synchro synchronisé
synchronisés synchronisées synchronisée team of duo solo partner partenaire partenaires binôme alterné alternés
alternées alternance chacun chacune each score résultat réalisé réalisée total totale totaux volume bilan durée temps
objectif pénalité pénalités penalty penalties dont hors complets complet complète complètes jour rm strength force to
build heavy lourd lourde lourds léger légère light moderate modéré warm wu échauffement renfo renforcement metcon wod
hyrox crossfit simulation aerox finisher buy cooldown cool retour aller allers retours ar la le les l d de des du à a
au aux en et ou par pour sur sous entre chaque selon catégorie catégories homme hommes femme femmes h f m rx scaled
dernier dernière premier première and the over bar barre barres plus moins no sans non stop fait faite faits faites
done kg kgs lb lbs km cal cals calorie calories reps rep répétitions répétition mètres metres meters mètre poids
chariot charge charges by per an all tout tous toute toutes chaque même temps fin début départ start finish dépassé
cap terminé x sur au max mini minimum env environ maxi tc time capped cap atteint jusqu jusqu'à until
run running runs course courir row rows rowing rower rowerg rameur ski skis skierg bike bikes bikeerg vélo echo assault
air erg ergs ergo ergos machine machines wall walls ball balls wallball wallballs burpee burpees box boxes jump jumps
jumping broad step steps stepup stepups overs goblet walking walk walks lunge lunges fente fentes arrière arrières
avant reverse front back overhead squat squats sumo split bulgarian bulgare sled sleds push pushs pull pulls farmer
farmers carry carries hold holds sandbag sandbags kettlebell kettlebells kb kbs dumbbell dumbbells db dbs haltère
haltères barbell bb russian american swing swings devil press presses floor bench strict kipping butterfly pullup
pullups chin chins traction tractions toes t2b ttb chest c2b muscle ring rings anneaux dip dips handstand hspu pushup
pushups pompe pompes sit situp situps abmat v hollow rock rocks plank planche gainage superman ghd hip hips extension
extensions thrust thrusts thruster thrusters clean cleans jerk jerks power hang snatch snatches deadlift deadlifts
soulevé soulevés terre sdt rdl romanian good morning mornings curl curls biceps triceps rope ropes corde cordes climb
climbs montée montées double doubles unders under single singles du dus saut sauts shuttle shuttles navette navettes
sprint sprints med medball slam slams plate plates disque disques ground gtoh ohs oh arm arms one alternating alt
lateral latéral latéraux bear crawl crawls inchworm inchworms jacks mountain climbers tuck tucks knee knees raise
raises wheel up ups down pistol pistols cossack rack racked suitcase zercher tire flip flips battle yoke bag landmine
renegade man maker makers cluster clusters bbj bbjs lunge doubles mixed race men women pro open relay relais station
stations roxzone ring biceps step-over step-overs facing bar-facing over-the-bar thrusters wall-ball wall-balls
burpee-box tire ball-slam slam-ball shoulder shoulders épaule épaules dos jambes legs core abdos abs gainage
ton ta tes mon ma mes er ère ème eme re nd nde st th utilisé utilisée utilisés utilisées partagé partagée partagés
partagées supplémentaire supplémentaires hand release deficit tempo seated standing kneeling ab roll rollout rollouts
hanging drag drags odd object stone stones atlas runner treadmill tapis incline inclinée marche jog jogging hill côte
frog skater skaters high butt kicks jack flutter scissors twist twists crunch crunches touch side bird dog glute
bridge bridges calf iso isometric isométrique chaise latérale dorsaux montées genoux talons fesses gauche droite
côté côtés jambe bras unilatéral unilatérale bilatéral each side alternate alternées par minute toutes
""".split())
SANTE_L = re.compile(r"kin[ée]|douleur|bless|\bgenou\b|tendin|tendon|\blca\b|p[ée]rios|adducteur|m[ée]decin|physio|r[ée][ée]duc|malade|maladie|cheville|lombaire|entorse|fracture|op[ée]ration|chirurg|\bmal\s+(?:au|à|aux)\b", re.I)
MOT = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*(?:[-/][^\W\d_]+(?:['’][^\W\d_]+)*)*")
PETITS = {"la", "le", "les", "l", "d", "de", "des", "du", "à", "a", "au", "aux", "en", "et", "ou", "par", "pour", "sur", "sous", "entre", "and", "the", "of", "to", "by", "per", "an"}


def _connu(m):
    m = m.lower()
    if len(m) == 1 or m in VOCAB or m.rstrip("s") in VOCAB or m.rstrip("x") in VOCAB:
        return True
    if any(rx.fullmatch(m) for _, _, rx, _ in MOUV_RE):  # « lungees », « snatches »
        return True
    parts = [p for p in re.split(r"[-/'’]", m) if p]
    return len(parts) > 1 and all(len(p) == 1 or p in VOCAB or p.rstrip("s") in VOCAB for p in parts)


def assainir(x, c):
    """Ligne publiable : mots du vocabulaire et nombres seulement ; None si commentaire ou santé."""
    if SANTE_L.search(x):
        return None
    mots = MOT.findall(x)
    inconnus = [m for m in mots if not _connu(m)]
    if not inconnus:
        return x[:160]
    mouv = any(rx.search(x) for _, _, rx, _ in MOUV_RE)
    if len(inconnus) / len(mots) > 0.25 and (not mouv or len(mots) >= 8):
        return None  # commentaire, pas une ligne du WOD
    y = MOT.sub(lambda m: m.group(0) if _connu(m.group(0)) else "\x00", x)
    y = re.sub(r"\s*\x00\s*", " ", y)
    y = re.sub(r"\(\s*\)|\[\s*\]", " ", y)
    y = re.sub(r" {2,}", " ", y).strip()
    for _ in range(3):  # séparateurs ou petits mots restés seuls en bout de ligne
        y = re.sub(r"^(?:[,;:/|+—–\-]\s*)+", "", y)
        y = re.sub(r"(?:\s*[,;/|+—–\-(])+$", "", y).strip()
        w = y.split(" ")
        while len(w) > 1 and w[-1] in PETITS:
            w.pop()
        y = " ".join(w)
    y = re.sub(r"\s+([,.)])", r"\1", y)
    if not re.search(r"[^\W_]", y):
        return None
    return y[:160]


def lire(texte, public=True):
    """{l: lignes, j, jt, kq} et km : le WOD tel qu'il est écrit."""
    L = lignes_wod(texte)
    C = [classe(x) for x in L]
    if "mv" not in C:
        return None, None
    km, kq = course_wod(L, C)
    j, pres = jambes(L, C)
    lib = {k: x for k, x, _, _ in MOUVEMENTS}
    if public:
        out = []
        for x, c in zip(L, C):
            y = assainir(x, c)
            if y:
                out.append(y)
    else:
        out = L
    w = {"l": out[:30], "j": j}
    if pres:
        w["jt"] = ", ".join(lib[k] for k in pres)
    if kq > 0:
        w["kq"] = kq
    km = km if 0 < km <= 15 else None
    return km, w


def lire_wod(a):
    """Course et contenu d'une box (HIIT, CrossFit, HYROX), lus dans la description Strava (à défaut le titre).
    Renvoie (km ou None, wod ou None) ; wod = {l : lignes telles qu'écrites, j : jambes 0 / 1 / 2, jt : mouvements de
    jambes, kq : km par tour d'un AMRAP sans score (pas compté)}."""
    if not BOX_T.search(a.get("sport_type") or ""):
        return None, None
    km, w = lire((a.get("description") or "").strip())
    if not w:
        km, w = lire(a.get("name") or "")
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
