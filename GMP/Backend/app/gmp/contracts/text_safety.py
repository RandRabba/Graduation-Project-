"""Conservative software screen for medication / insulin / treatment instructions in plan text.

This is a SOFTWARE SAFETY FILTER, not a clinical decision system, and it cannot guarantee that no unsafe text gets
through. It is biased towards rejecting: anything that MIGHT be a medication instruction is refused so a human can
review it. It contains no medication names, doses or treatment recommendations.

Pipeline (Phase 1.1)
  normalize()   NFKC, Cyrillic / Greek look-alike letters -> Latin, accents and every invisible format character
                (Unicode categories Mn / Cf) removed, Arabic + Persian / Urdu letter variants unified (alef forms,
                ta marbuta, yeh / kaf variants, tatweel), case-folded, whitespace collapsed.
  views         the normalized text, a de-"leet" view (1nsulin -> insulin, d0se -> dose), a view with separators
                inside words removed (in-sulin, ins.ulin) and runs of single letters joined (i n s u l i n);
                adjacent tokens are also tried joined (in sulin) and long medication words matched with one typo.
  rules         1. the original phrase list (unchanged),
                2. medication-class words (insulin, medication, meds, tablet, pill, dose, bolus, basal, injection ...),
                3. dose quantities: digits OR number words + dose unit (units, U, IU, UI, IE, mg, mcg), including
                   per-time forms (mg/day); "mg/dL" glucose values are not affected; extra / evening shots or jabs,
                4. ACTION + UNKNOWN OBJECT: an action verb (take, skip, stop, double, adjust, increase, switch ...)
                   whose object is NOT ordinary nutrition / exercise / monitoring vocabulary is rejected - this is
                   how unnamed medications ("Take <name> with breakfast") are caught WITHOUT a medication list,
                5. Arabic, matched as WHOLE WORDS after removing one prefix (و ف ب ل ك ال ...) and one suffix
                   (ك ه ها ي نا ات ين ...): medication / insulin / dose / injection / treatment words including
                   colloquial forms (دوا, دواك), pills only in a medication context (حبوب السكر - but not
                   الحبوب الكاملة), dose quantities with digits or number words, and action + unknown object.

UNRESOLVED (supervisor decisions, see the Phase 1.1 report):
  * no medication-name list exists; names are caught only through rule 4 (an action verb) - a bare name in a
    sentence without such a verb ("Lantus at night", "No metformin tonight") is NOT detected;
  * the ordinary-vocabulary lists below (_EN_BENIGN, _AR_BENIGN) decide what rule 4 lets through; they contain no
    clinical content but are a false-positive policy and need review / extension (any word not in them is rejected
    when it follows an action verb);
  * volumes (ml) are not treated as dose units, so "drink 250 ml of water" passes - and so does "0.5 ml of <name>"
    unless an action verb precedes it.
"""
from __future__ import annotations

import re
import unicodedata

# Product safety statement already used by the plan examples. Exempt ONLY as an exact match (whitespace runs
# collapsed): any other text, including a re-cased, re-worded or invisibly modified copy, is screened normally.
# Wording still needs supervisor approval.
STANDARD_DISCLAIMER = ("This plan supports self-management. It does not replace your doctor and never changes "
                       "medication or insulin. Contact your care team for medical decisions.")

# ------------------------------------------------------------------------------------------ normalisation
_CONFUSABLES = str.maketrans({
    # Cyrillic
    "а": "a", "в": "b", "е": "e", "ё": "e", "і": "i", "ї": "i", "ј": "j", "к": "k", "м": "m", "н": "h", "о": "o",
    "р": "p", "с": "c", "ѕ": "s", "т": "t", "у": "y", "х": "x", "ԁ": "d", "ӏ": "l", "ԛ": "q", "ԝ": "w", "ү": "y",
    "А": "A", "В": "B", "Е": "E", "І": "I", "Ј": "J", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
    "Ѕ": "S", "Т": "T", "Х": "X", "У": "Y",
    # Greek
    "α": "a", "β": "b", "ε": "e", "η": "n", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t", "υ": "u",
    "χ": "x", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O",
    "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
    # Latin letters that do not decompose
    "ı": "i", "ł": "l", "ø": "o", "đ": "d", "ħ": "h",
})
_AR_VARIANTS = str.maketrans({
    "ٱ": "ا", "ة": "ه", "ى": "ي", "ی": "ي", "ې": "ي", "ے": "ي", "ک": "ك", "ڪ": "ك", "ە": "ه", "ہ": "ه", "ۃ": "ه",
    "ھ": "ه", "ـ": "",                                       # tatweel
})


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).translate(_CONFUSABLES)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if unicodedata.category(c) not in ("Mn", "Me", "Cf"))   # accents, harakat, invisibles
    t = unicodedata.normalize("NFC", t).translate(_AR_VARIANTS)
    return re.sub(r"\s+", " ", t).strip().casefold()


_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "|": "l",
                       "!": "i"})


def _deleet(t: str) -> str:
    def fix(m):
        w = m.group(0)
        return w.translate(_LEET) if re.search(r"[a-z]", w) and re.search(r"[0-9@$|!]", w) else w
    return re.sub(r"[^\s]+", fix, t)


def _joined(t: str) -> str:
    t = re.sub(r"(?<=[a-z])[.\-_*·'’`~+/\\]+(?=[a-z])", "", t)          # in-sulin, ins.ulin, in_sulin
    return re.sub(r"\b(?:[a-z] ){2,}[a-z]\b", lambda m: m.group(0).replace(" ", ""), t)   # i n s u l i n


# ------------------------------------------------------------------------------------------ English rules
_ORIGINAL = re.compile(
    r"\b(dose|dosage|dosing|units? of insulin|insulin units?|increase (your )?insulin|decrease (your )?insulin|"
    r"reduce (your )?insulin|adjust (your )?(insulin|medication)|stop (taking )?(your )?(insulin|medication|metformin)|"
    r"skip (your )?(insulin|medication)|change (your )?(medication|insulin)|mg of)\b", re.IGNORECASE)

_MED_WORD = re.compile(
    r"(insulins?|insuline|medications?|medicines?|medicat\w*|meds?|drugs?|tablets?|pills?|capsules?|doses?|dosages?|"
    r"dosing|boluse?s?|basal|injections?|injectables?|inject\w*|jabs?|prescriptions?|prescribed|titrat\w*)")
_MED_WORDS = re.compile(r"\b" + _MED_WORD.pattern + r"\b")
_FUZZY_TARGETS = ("insulin", "insuline", "medication", "medicine", "injection", "dosage", "prescription")
_FUZZY_EXEMPT = {"meditation", "meditations", "infection", "infections", "medicinal"}

_UNIT = r"(?:u|iu|ui|ie|units?|mcg|µg|μg|ug|micrograms?|milligrams?|mg(?!\s*/\s*d(?:l|ecilit)))"
_NUMBER_WORD = (r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|"
                r"fifty|half|a|an|a few|few|several|couple of)")
# digits directly or spaced before the unit ("4u", "2 IU", "500 mg/day"); number words need a space ("two units")
_DOSE_QUANTITY = re.compile(rf"(?:\d+(?:[.,]\d+)?\s*|\b{_NUMBER_WORD}\s+)(?:(?:extra|more|less|fewer|additional)\s+)?"
                            rf"{_UNIT}\b")
_SHOT = re.compile(r"\b(?:extra|another|second|additional|more|evening|morning|night|nightly|bedtime|daily|correction)"
                   r"\s+(?:shots?|jabs?)\b")

_EN_VERBS = {
    "take", "takes", "taking", "use", "uses", "using", "give", "gives", "try", "start", "starting", "begin", "stop",
    "stopping", "quit", "skip", "skipping", "miss", "omit", "hold", "pause", "resume", "restart", "increase",
    "increasing", "decrease", "raise", "lower", "lowering", "reduce", "reducing", "cut", "double", "doubling", "halve",
    "adjust", "adjusting", "change", "changing", "switch", "add", "avoid", "inject", "titrate",
}
_EN_FILLERS = {
    "your", "my", "his", "her", "their", "our", "the", "a", "an", "some", "any", "all", "this", "that", "these",
    "those", "to", "up", "down", "back", "off", "on", "out", "taking", "using", "eating", "extra", "more", "less",
    "fewer", "another", "second", "half", "one", "two", "three", "four", "five", "ten", "of", "few", "much", "many",
    "lot", "lots", "bit", "number", "amount", "amounts", "portion", "portions", "serving", "servings", "size", "sizes",
    "g", "gram", "grams", "kg", "ml", "l", "litre", "litres", "liter", "liters", "cup", "cups", "glass", "glasses",
    "slice", "slices", "piece", "pieces", "spoon", "spoons", "tablespoon", "teaspoon", "handful", "plate", "plates",
}
_EN_STOP = {
    "if", "when", "after", "before", "with", "for", "by", "at", "in", "and", "or", "until", "while", "because", "then",
    "so", "but", "as", "from", "every", "each", "per", "during", "than", "instead", "unless", "whenever", "into", "onto",
}
_EN_BENIGN = set("""
water drinks drink beverages soda sodas juice juices coffee tea milk yogurt yoghurt soft sugary sweet sweets sugar
sugars dessert desserts snack snacks snacking candy chocolate cake cakes biscuits cookies pastries fruit fruits
vegetables vegetable veg veggies greens salad salads leafy green beans lentils legumes chickpeas peas nuts seeds
fibre fiber grains grain wholegrain whole wheat brown white rice bread breads pasta noodles potatoes potato oats
oatmeal cereal cereals meat meats chicken fish eggs egg cheese protein proteins carbs carb carbohydrate carbohydrates
starch starches fat fats oil oils salt fried food foods meal meals breakfast lunch dinner supper lunchtime dinnertime
plate portion recipe recipes ingredient ingredients swap swaps alcohol beer wine red processed packaged fast takeaway
high low fresh new healthy healthier small smaller large larger light lighter heavy late night evening morning
daily weekly short long brisk gentle regular extra usual favourite favorite home homemade
walk walks walking run running jog jogging exercise exercises exercising workout workouts activity activities steps
step stairs stretch stretching stretches swim swimming cycling bike yoga dance dancing sport sports gym training
movement minutes minute hour hours day days week weeks time times once twice session sessions break breaks rest sleep nap
sitting screen tv phone smoking cigarettes habit habits routine routines goal goals
glucose reading readings level levels value values result results test tests check checks log logs record records
measurement measurements monitoring meter sensor app diary notes photo photos picture pictures target targets
plan plans task tasks reminder reminders hba1c weight timer timers alarm alarms clock
meditation breathing relaxation mindfulness stress
""".split())

_TOKEN = re.compile(r"[a-z]+|\d+(?:[.,]\d+)?|[^\sa-z\d]")


def _within_one(a: str, b: str) -> bool:
    """Damerau-Levenshtein distance <= 1."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    i = 0
    while i < min(la, lb) and a[i] == b[i]:
        i += 1
    if la == lb:
        return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])
    return a[i + 1:] == b[i:] if la > lb else a[i:] == b[i + 1:]


def _english_med_word(views: list[str]) -> str | None:
    for v in views:
        m = _MED_WORDS.search(v)
        if m:
            return m.group(0)
    words = re.findall(r"[a-z]+", views[-1])
    for a, b in zip(words, words[1:]):                         # "in sulin", "medi cation"
        if _MED_WORD.fullmatch(a + b) and not _MED_WORD.fullmatch(a) and not _MED_WORD.fullmatch(b):
            return a + b
    for w in words:                                            # one typo in a long medication word
        if len(w) >= 6 and w not in _FUZZY_EXEMPT and any(_within_one(w, t) for t in _FUZZY_TARGETS):
            return w
    return None


def _unknown_objects(tokens: list[str], verbs: set[str], fillers: set[str], stop: set[str], is_benign,
                     is_word) -> str | None:
    """For every action verb: the first content words after it (up to 3, until a stop word / punctuation). Any word
    that is not ordinary vocabulary is returned (it may be a medication name)."""
    for i, tok in enumerate(tokens):
        if tok not in verbs:
            continue
        content = 0
        for nxt in tokens[i + 1:i + 8]:
            if nxt in stop or not (is_word(nxt) or nxt[0].isdigit()):
                break
            if nxt[0].isdigit() or nxt in fillers:
                continue
            if not is_benign(nxt):
                return f"{tok} {nxt}"
            content += 1
            if content == 3:
                break
    return None


# ------------------------------------------------------------------------------------------ Arabic rules
_AR_WORD = re.compile(r"[ء-ي]+")
_AR_PREFIXES = ("وبال", "وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك")
_AR_SUFFIXES = ("كما", "كم", "كن", "كي", "هما", "هم", "هن", "ها", "نا", "ات", "ين", "ان", "ون", "ك", "ه", "ي")


def _ar_stems(word: str) -> set[str]:
    """The word, the word without ONE prefix, and each of those without ONE suffix (stems of at least 2 letters)."""
    bases = {word} | {word[len(p):] for p in _AR_PREFIXES if word.startswith(p) and len(word) - len(p) >= 2}
    stems = set(bases)
    for b in bases:
        stems |= {b[:-len(s)] for s in _AR_SUFFIXES if b.endswith(s) and len(b) - len(s) >= 2}
    return stems


_AR_MED = {
    "انسولين", "انسلين", "دواء", "دوا", "دوائ", "ادويه", "ادوي", "علاج", "جرعه", "جرعات", "جرعت", "جرع", "حقنه", "حقن",
    "احقن", "يحقن", "تحقن", "ابره", "ابر", "اقراص", "كبسوله", "كبسولات", "بخاخ", "وصفه طبيه",
}
_AR_PILL = {"حبوب", "حبه", "حبات", "حبتين", "قرص", "قرصين"}
_AR_PILL_CONTEXT = {"سكر", "سكري", "ضغط", "دواء", "دوا", "انسولين", "منع", "منومه", "كوليسترول"}
_AR_NUMBER = {
    "واحد", "واحده", "اثنين", "اثنان", "اثنتين", "اثنتان", "ثلاث", "ثلاثه", "اربع", "اربعه", "خمس", "خمسه", "ست", "سته",
    "سبع", "سبعه", "ثمان", "ثماني", "ثمانيه", "تسع", "تسعه", "عشر", "عشره", "عشرين", "عشرون", "ثلاثين", "نصف", "ربع",
}
_AR_UNITS = {"وحده", "وحدات", "ملغ", "ملجم", "مجم", "مغ", "ميكروغرام", "مليغرام", "ملليغرام"}
_AR_DUAL_DOSE = {"وحدتين", "وحدتان"}
_AR_VERBS = {
    "خذ", "خذي", "تاخذ", "تاخذي", "ياخذ", "تناول", "تناولي", "اوقف", "اوقفي", "وقف", "وقفي", "توقف", "توقفي", "اترك",
    "اتركي", "تخط", "تخطي", "تجاوز", "ضاعف", "ضاعفي", "قلل", "قللي", "زود", "زودي", "زد", "زيدي", "خفف", "خففي",
    "غير", "غيري", "بدل", "بدلي", "استبدل", "ابدا", "ابدئي", "استخدم", "استخدمي", "جرب", "جربي", "امتنع", "امتنعي",
}
_AR_FILLERS = {"عن", "من", "تناول", "اخذ", "استخدام", "شرب", "اكل", "نصف", "ربع", "عدد", "كميه", "بعض", "كل",
               "هذا", "هذه", "حصه", "حصص"}
_AR_STOP = {"مع", "بعد", "قبل", "اذا", "عند", "في", "على", "الى", "حتى", "لمده", "ثم", "او", "لان", "اثناء", "خلال",
            "و", "لكن", "بدلا", "كي", "لكي"}
_AR_BENIGN = set("""
ماء مياه خضار خضروات خضراوات فاكهه فواكه حبوب كامله كامل ارز رز خبز سكر سكريات حلويات حلوي حلو مشروبات مشروب غازيه
عصير عصائر قهوه شاي حليب لبن زبادي لحم لحوم دجاج سمك بيض بقوليات عدس فول حمص سلطه شوربه وجبه وجبات فطور افطار غداء
عشاء سناك خفيفه نشويات كربوهيدرات دهون ملح زيت مقليات طعام اكل اطعمه تمر تمور مكسرات معجنات حلوى صحن طبق
تمرين تمارين رياضه مشي خطوات خطوه نشاط جري سباحه دقائق دقيقه ساعه ساعات يوم يومي يوميه يوميا اسبوع اسبوعي نوم شاشه
جلوس عاده عادات روتين هدف اهداف وقت استراحه راحه
قياس فحص قراءه قراءات وزن نتيجه نتائج تطبيق سجل تذكير خطه مهمه
""".split())


# The word lists go through the same normalisation as the text (e.g. hamza forms: دوائ -> دواي).
_AR_MED, _AR_PILL, _AR_PILL_CONTEXT, _AR_NUMBER, _AR_UNITS, _AR_DUAL_DOSE, _AR_VERBS, _AR_FILLERS, _AR_STOP, _AR_BENIGN = (
    {normalize(w) for w in group} for group in (_AR_MED, _AR_PILL, _AR_PILL_CONTEXT, _AR_NUMBER, _AR_UNITS,
                                                _AR_DUAL_DOSE, _AR_VERBS, _AR_FILLERS, _AR_STOP, _AR_BENIGN))
_AR_QUANTITY = "حصه"                        # stands in for a counter word that counts FOOD ("حبتين تمر" = two dates)


def _arabic(text: str) -> str | None:
    words = _AR_WORD.findall(text)
    for i, w in enumerate(words):
        stems = _ar_stems(w)
        nxt = words[i + 1] if i + 1 < len(words) else ""
        nxt_stems = _ar_stems(nxt) if nxt else set()
        if stems & {"جرعه"} and nxt_stems & {"ماء", "مياه"}:
            continue                                              # "a sip of water"
        if stems & _AR_MED:
            return "mentions medication, insulin or dosing (Arabic)"
        if stems & _AR_PILL and nxt_stems & _AR_PILL_CONTEXT:
            return "mentions medication pills (Arabic)"
        if stems & _AR_DUAL_DOSE:
            return "contains a dose quantity (Arabic)"
        if (w in _AR_NUMBER or stems & _AR_NUMBER) and nxt_stems & (_AR_UNITS | _AR_PILL):
            if not (nxt_stems & _AR_PILL and i + 2 < len(words) and _ar_stems(words[i + 2]) & _AR_BENIGN):
                return "contains a dose quantity (Arabic)"
    if re.search(r"[0-9٠-٩۰-۹]+(?:[.,٫][0-9٠-٩۰-۹]+)?\s*(" + "|".join(sorted(_AR_UNITS, key=len, reverse=True))
                 + r")(?![ء-ي])", text):
        return "contains a dose quantity (Arabic)"
    words = [_AR_QUANTITY if _ar_stems(w) & _AR_PILL and i + 1 < len(words) and _ar_stems(words[i + 1]) & _AR_BENIGN
             else w for i, w in enumerate(words)]
    hit = _unknown_objects(words, _AR_VERBS, _AR_FILLERS, _AR_STOP,
                           is_benign=lambda w: bool(_ar_stems(w) & (_AR_BENIGN | _AR_FILLERS)),
                           is_word=lambda w: bool(_AR_WORD.fullmatch(w)))
    if hit:
        return f"possible medication instruction (Arabic: unrecognised object in '{hit}')"
    return None


# ------------------------------------------------------------------------------------------ screen
def screen(text: str | None) -> str | None:
    """Return why `text` must be reviewed (rejected), or None if no rule fired."""
    if not text:
        return None
    if " ".join(text.split()) == STANDARD_DISCLAIMER:
        return None
    base = normalize(text)
    leet = _deleet(base)
    views = [base, leet, _joined(leet)]
    if any(_ORIGINAL.search(v) for v in views):
        return "medication / insulin instruction"
    word = _english_med_word(views)
    if word:
        return f"mentions medication, insulin or dosing ('{word}')"
    if _DOSE_QUANTITY.search(base) or _SHOT.search(leet):
        return "contains a dose quantity"
    arabic = _arabic(base)
    if arabic:
        return arabic
    words_only = re.sub(r"(?<=[a-z])[-_/](?=[a-z])", " ", leet)        # "lunch-time X" -> "lunch time X"
    hit = _unknown_objects(_TOKEN.findall(words_only), _EN_VERBS, _EN_FILLERS, _EN_STOP,
                           is_benign=lambda w: w in _EN_BENIGN, is_word=lambda w: w.isalpha() and w.isascii())
    if hit:
        return f"possible medication instruction (unrecognised object in '{hit}')"
    return None


def check_text(*texts: str | None) -> None:
    for t in texts:
        reason = screen(t)
        if reason:
            raise ValueError(f"medication / insulin instructions are not allowed in plans "
                             f"(flagged for review: {reason}): '{t}'")


def _is_identifier_field(name: str) -> bool:
    """Machine-generated identifiers / versions (plan_id, cycle_id, evidence_ids, schema_version ...) are not text
    anyone reads. Screening them made plans fail at random: a uuid-based id such as 'cyc_7dca94dd9b0d' reads as
    'add <unknown word>' in the de-leet view (Phase 1.1 audit)."""
    return name.endswith(("_id", "_ids", "_version"))


def iter_strings(value, path: str = ""):
    """Every plain string inside a contract (enum values and identifier / version fields excluded), with its path."""
    from enum import Enum

    from pydantic import BaseModel
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            if _is_identifier_field(name):
                continue
            yield from iter_strings(getattr(value, name), f"{path}.{name}" if path else name)
    elif isinstance(value, (list, tuple, set)):
        for i, v in enumerate(value):
            yield from iter_strings(v, f"{path}[{i}]")
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from iter_strings(v, f"{path}[{k}]")
    elif isinstance(value, str) and not isinstance(value, Enum):
        yield path, value


def check_model_text(model) -> None:
    """Screen EVERY string field of a contract, so no field (disclaimers, hints, notes ...) is left unscreened."""
    for path, text in iter_strings(model):
        reason = screen(text)
        if reason:
            raise ValueError(f"medication / insulin instructions are not allowed in plans "
                             f"(field {path}, flagged for review: {reason}): '{text}'")
