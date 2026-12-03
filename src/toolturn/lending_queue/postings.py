from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from collections import defaultdict
from math import log


def field_grams(title, text, anchors):
    headline = Counter(fragments(title))
    paragraphs = Counter(fragments(text))
    keywords = Counter({part:1 for entry in anchors for part in fragments(entry)})
    return headline, paragraphs, keywords


class Postings:
    def __init__(self, rows):
        self.documents = {}
        self.tags = {}
        self.display = {}
        self.terms = defaultdict(dict)
        populations = [0,0,0]
        self.lengths = {}
        for row in rows:
            handle = row['key']
            self.documents[handle] = row
            label = searchable(row['label'])
            description = searchable(row['body'])
            self.display[handle] = (label,description)
            terms = tuple(searchable(tag) for tag in row['tags'])
            self.tags[handle] = terms
            fields = field_grams(label,description,terms)
            counts = tuple(sum(field.values()) for field in fields)
            self.lengths[handle] = counts
            for position,length in enumerate(counts):
                populations[position] += length
            for symbol in set().union(*fields):
                self.terms[symbol][handle] = tuple(field.get(symbol,0) for field in fields)
        self.mean = tuple(max(1, mass/max(1,len(rows))) for mass in populations)

    def lexical(self, query, eligible):
        evidence = defaultdict(float)
        requests = set(word for unit in query for word in fragments(unit))
        for symbol in sorted(requests):
            matched = self.terms.get(symbol)
            if not matched:
                continue
            inverse_frequency = log(1+(len(self.documents)-len(matched)+.5)/(len(matched)+.5))
            for candidate, occurrences in matched.items():
                if candidate not in eligible:
                    continue
                ranked = zip(occurrences,self.lengths[candidate],self.mean,(2.5,1.0,2.0))
                weighted = sum(bias*appear/(0.4+0.6*length/mean) for appear,length,mean,bias in ranked)
                evidence[candidate] += inverse_frequency * weighted / (1.1+weighted)
        return evidence

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        cited = {}
        for identifier in eligible:
            label, detail = self.display[identifier]
            found = [point for word in terms if (point := detail.find(word)) >= 0]
            if found:
                found.sort()
                concentration = (len(found)*2)/(1+found[-1]-found[0])
                cited[identifier] = concentration + 2*sum(word in label for word in terms)
        return cited


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


from math import log1p


def domain_lane(postings, intent, candidates):
    explicit = intent.facts.get('material')
    features = ('tool_type', 'material', 'handoff')
    sizes = [intent.facts[name] for name in ('start', 'end', 'walk_penalty') if type(intent.facts.get(name)) in (int,float)]
    result = {}
    for ref in sorted(candidates):
        listing = postings.documents[ref]['fields']
        gain = 0.0
        for name in features:
            value = listing[name]
            if type(value) in (float,int):
                related = min((abs(value-size)/(1+abs(size)) for size in sizes),default=1.0)
                gain += 1/(1+related)
            elif isinstance(value,list):
                wanted = set(intent.positive)
                gain += len(wanted.intersection(map(str,value)))
            elif explicit is not None and searchable(str(value)) == searchable(str(explicit)):
                gain += 3
            else:
                visible = searchable(str(value))
                gain += sum(1 for term in intent.positive if term in visible)
        if gain > 0:
            result[ref] = log1p(gain)
    return result
