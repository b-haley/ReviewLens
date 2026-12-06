"""Text-only weak ABSA supervision based on the reviewed RuReviews pilot."""

import re

# Longer, more specific expressions are used before generic cues.
CUES = {
    "quality": {
        "positive": r"\b(?:хорошее|отличное|высокое|прекрасное) качество\w*\b|"
                    r"\b(?:аккуратно (?:сшит\w*|пошит\w*)|(?:сшит\w*|пошит\w*) аккуратно|"
                    r"ровные швы|без брака|нет (?:брака|дефектов)|приятн\w* (?:ткань|материал)|"
                    r"мягк\w* ткань|выглядит отлично|товар понравился|(?:отличн\w*|хорош\w*) "
                    r"(?:платье|кофта|юбка|ткань|материал|товар|вещь))\b",
        "negative": r"\b(?:плохое|ужасное|отвратительное|низкое) качество\w*\b|"
                    r"\b(?:качество (?:ужасное|плохое|отвратительное)|некачествен\w*|"
                    r"с (?:браком|дефектом)|торчат нит\w*|кривые швы|швы разошлись|"
                    r"после стирки (?:сел\w*|полинял\w*|растянул\w*)|"
                    r"(?:быстро|сразу) (?:порвал\w*|сломал\w*|отвалил\w*)|"
                    r"просвечивает|цвет не совпадает с (?:фото|картинкой)|"
                    r"галимая синтетика|неприятн\w* (?:запах|на ощупь))\b",
        "neutral": r"\b(?:из хлопка|из синтетики|на ощупь тонк\w*|ткань тонк\w*|материал синтетика)\b",
    },
    "size": {
        "fits": r"\b(?:не (?:маломерит|большемерит)|(?:ид[её]т|идут|точно|ч[её]тко) в размер|"
                r"размер (?:подош[её]л|соответствует)|подош[её]л по размеру|"
                r"как на меня сшит\w*|сел\w* идеально|сидит отлично)\b",
        "runs_small": r"\b(?:маломер\w*|размер маловат\w*|на размер меньше заявленного|"
                      r"слишком тесн\w*|оказал\w* мал[аоы]?|(?:рукава короткие|короткие рукава)"
                      r".{0,30}размер не подош[её]л)\b",
        "runs_large": r"\b(?:большемер\w*|размер великоват\w*|мне велик\w*|"
                      r"слишком свободн\w*|на размер больше заявленного)\b",
        "mixed": r"\b(?:не подош[её]л\w* по размеру|размер не подош[её]л|размер не соответствует"
                 r"(?:\s+заявленному)?)\b",
        "neutral": r"\b(?:на этикетке указан\w* размер|выбирал\w* размер|взял\w* свой размер)\b",
    },
    "completeness": {
        "complete": r"\b(?:комплект полн\w*|все на месте|вс[её] на месте|полн\w* комплект\w*|"
                    r"весь комплект|обе штуки|две штуки,? как заказывал\w*)\b",
        "incomplete": r"\b(?:неполн\w* комплект\w*|не хватает (?:части|детал\w*|штук\w*)|"
                      r"в комплекте не (?:было|оказалось)|(?:шорты|ремень|пояс) не положили|"
                      r"из (?:двух|тр[её]х|четыр[её]х|пяти|шести) пришл\w* (?:одн\w*|две|три|четыре|пять))\b",
        "wrong": r"\b(?:прислали (?:другой товар|другую вещь|не тот комплект)|"
                 r"вместо .{2,22} (?:прислали|получил[аи]) (?!другой цвет|другой размер)\w+)\b",
        "mixed": r"\b(?:не положили (?:маленький )?подарок|подарка не положили)\b",
        "neutral": r"\b(?:в комплекте (?:есть|был\w*)|ид[её]т в комплекте)\b",
    },
    "delivery": {
        "positive": r"\b(?:быстрая доставка|доставили (?:быстро|вовремя|раньше срока)|"
                    r"(?:приш[её]л\w*|пришл\w*) (?:довольно )?быстро|"
                    r"заказ выполнен быстро|посылка пришла вовремя)\b",
        "negative": r"\b(?:(?:очень )?долгая доставка|достав\w* (?:долго|с опозданием)|"
                    r"курьер опоздал|доставка задержал\w*|через почти месяц|"
                    r"(?:товар|заказ|посылка) (?:так и )?не при(?:ш[её]л|шл[аои])|"
                    r"(?:заказ|посылк\w*) не получил\w*|не отслеживал\w*|дал\w* не тот трек)\b",
        "neutral": r"\b(?:заказ ш[её]л месяц|доставка месяц|курьером|доставили в пункт выдачи)\b",
    },
    "packaging": {
        "positive": r"\b(?:хорошо упакова\w*|упакова\w* хорошо|"
                    r"(?:аккуратно|над[её]жно|отлично) упакова\w*|"
                    r"упаковка (?:целая|хорошая)|коробка (?:целая|цел[ао]))\b",
        "negative": r"\b(?:плохо упакова\w*|упакова\w* плохо|(?:коробка|упаковка|пакет) "
                    r"(?:вся |весь )?(?:помят\w*|порван\w*|поврежд[её]н\w*|мокр\w*|вскрыт\w*)|"
                    r"мят\w* (?:упаковка|коробка)|без защитной упаковки)\b",
        "neutral": r"\b(?:в картонной коробке|в бумажном пакете|упакова\w* в пакет)\b",
    },
}
PATTERNS = {head: {label: re.compile(expr, re.IGNORECASE) for label, expr in clauses.items()}
            for head, clauses in CUES.items()}
TOPICS = {
    "quality": r"качеств|ткан|материал|шов|шв[ыо]|поши|сши|брак|дефект|синтетик|хлоп|порвал",
    "size": r"размер|маломер|большемер|посадк|сидит|сел[аи]?|коротк|рукав|великоват",
    "completeness": r"комплект|подар|не полож|не хват|вместо",
    "delivery": r"достав|курьер|приш|посылк|заказ|трек|получ",
    "packaging": r"упаков|короб|пакет|тар[ауы]",
}
TOPICS = {head: re.compile(expr, re.IGNORECASE) for head, expr in TOPICS.items()}
POSITIVE = re.compile(r"\b(?:вс[её] понравилось|очень понравил\w*|очень довол\w+|рекомендую|"
                      r"отличная вещь|вс[её] отлично|супер)\b", re.IGNORECASE)
NEGATIVE = re.compile(r"\b(?:разочарован\w*|не рекомендую|не понравил\w*|не оправдал\w* ожидани\w*|"
                      r"деньги на ветер|пожалел\w* о покупке)\b", re.IGNORECASE)
AMBIGUOUS = re.compile(r"\b(?:но|однако|хотя|только вот|жаль|не знаю|не увер\w*|"
                       r"сомневаюсь|ожидал\w*|обидно|увы|если бы|как будто)\b", re.IGNORECASE)
NEGATED = re.compile(r"\b(?:не|нет|без|никаких|никакого)\s+(?:\w+\s+)?$", re.IGNORECASE)
POS_LABELS = {"positive", "complete", "fits"}
NEG_LABELS = {"negative", "incomplete", "wrong", "runs_small", "runs_large"}
DEFECT = re.compile(r"просвечивает|цвет не совпадает", re.IGNORECASE)
WEAK_PRAISE = re.compile(r"аккуратно|выглядит", re.IGNORECASE)


def aspect_match(text, head):
    matched = {}
    for label, pattern in PATTERNS[head].items():
        for match in pattern.finditer(text):
            if not NEGATED.search(text[max(0, match.start() - 30):match.start()]):
                matched[label] = match
                break
    if head == "size" and ("runs_small" in matched or "runs_large" in matched):
        matched.pop("mixed", None)
    if head == "delivery" and "negative" in matched and "не тот трек" in matched["negative"][0].lower():
        successful = re.search(r"\bно (?:товар|заказ) приш[её]л\b", text, re.IGNORECASE)
        if successful:
            matched["positive"] = successful
    if not matched:
        return None, {}
    if len(matched) > 1:
        matched.pop("neutral", None)
    if (head == "quality" and "positive" in matched and "negative" in matched
            and DEFECT.search(matched["negative"][0]) and WEAK_PRAISE.search(matched["positive"][0])):
        return "negative", matched
    label = next(iter(matched)) if len(matched) == 1 else "mixed"
    return label, matched


def annotate(text):
    labels = {}
    evidence = {}
    positive = []
    negative = []
    for head in PATTERNS:
        label, matches = aspect_match(text, head)
        if label is None:
            labels[head] = None if TOPICS[head].search(text) else "not_mentioned"
            continue
        labels[head] = label
        evidence[head] = [span(match) for cue, match in matches.items() if cue == label or label == "mixed"]
        positive.extend(match for cue, match in matches.items() if cue in POS_LABELS)
        negative.extend(match for cue, match in matches.items() if cue in NEG_LABELS or cue == "mixed")
    for match in POSITIVE.finditer(text):
        if not NEGATED.search(text[max(0, match.start() - 30):match.start()]):
            positive.append(match)
    negative.extend(NEGATIVE.finditer(text))
    if negative:
        labels["contains_negative"] = True
        evidence["contains_negative"] = [span(negative[0])]
    elif positive and not AMBIGUOUS.search(text):
        labels["contains_negative"] = False
    if positive and negative:
        labels["sentiment"] = "mixed"
    elif negative and not AMBIGUOUS.search(text):
        labels["sentiment"] = "negative"
    elif positive and labels.get("contains_negative") is False:
        labels["sentiment"] = "positive"
    elif (labels.get("contains_negative") is None
          and any(value == "neutral" for value in labels.values())
          and all(value in ("neutral", "not_mentioned") for value in labels.values())
          and not AMBIGUOUS.search(text) and len(text.split()) <= 7):
        labels["sentiment"] = "neutral"
        labels["contains_negative"] = False
    return labels, evidence


def span(match):
    return {"start": match.start(), "end": match.end(), "text": match[0]}
