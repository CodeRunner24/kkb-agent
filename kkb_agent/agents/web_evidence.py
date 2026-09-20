"""Iteration 5: bind numerical claims to cited documents and monthly report dimensions."""
import re
import math
from dataclasses import replace
from urllib.parse import urlsplit

from kkb_agent.agents import verifier
from kkb_agent.tools import Workspace
from kkb_agent.tools.bddk_live import normalize

MONTHS = ('ocak', 'subat', 'mart', 'nisan', 'mayis', 'haziran', 'temmuz', 'agustos',
          'eylul', 'ekim', 'kasim', 'aralik')


def periods_in(text):
    text = normalize(text)
    periods = {f'{int(y):04d}-{int(m):02d}' for y, m in
               re.findall(r'\b(20\d{2})[-/](0?[1-9]|1[0-2])(?!\d)', text)}
    for month, name in enumerate(MONTHS, 1):
        for year in re.findall(r'\b' + name + r'\s+(20\d{2})\b', text):
            periods.add(f'{year}-{month:02d}')
        for year in re.findall(r'\b(20\d{2})\s+' + name + r'\b', text):
            periods.add(f'{year}-{month:02d}')
    return periods

URL = re.compile(r'https?://[^\s<>\]\[)"*]+')


def urls(question):
    return list(dict.fromkeys(u.rstrip('.,;') for u in URL.findall(question)))


def monthly_request(question):
    return any('bddk.org.tr' == (urlsplit(u).hostname or '').removeprefix('www.')
               and '/bultenaylik' in urlsplit(u).path.lower() for u in urls(question))


def result_problem(question, result):
    if result.tool == 'web_search':
        return 'Arama özeti sayısal kanıt değildir; kaynak belgesi okunmalı.'
    if not monthly_request(question) and result.tool in ('get_series', 'run_sql', 'extend_table'):
        # Hybrid questions also cite lakehouse/SQL evidence; hybrid.check checks their source coverage.
        return None
    source_urls = [s.url for s in result.output.sources if s.url]
    requested = urls(question)
    if requested and not any(
        (urlsplit(u).hostname or '').removeprefix('www.') ==
        (urlsplit(v).hostname or '').removeprefix('www.')
        for u in requested for v in source_urls):
        return 'İstenen kaynak ile sayının kaynağı eşleşmiyor.'
    if not monthly_request(question):
        return None
    context = result.output.extra.get('evidence_context', {})
    if context.get('frequency') != 'monthly':
        return 'Aylık bülten kanıtı yok; günlük bülten veya sayfa menüsü aylık değer yerine kullanılamaz.'
    for dimension in ('indicator', 'period', 'sector', 'column', 'unit'):
        if not context.get(dimension):
            return 'Aylık kanıtın bağlamı eksik: ' + dimension
    q = normalize(URL.sub('', question))
    if normalize(context['indicator']) not in q:
        return 'Gösterge adı soruyla eşleşmiyor; istenen kalem açıkça doğrulanmalı.'
    periods = periods_in(q)
    if periods and context['period'] not in periods:
        return 'Aylık kanıtın dönemi istenen dönemle eşleşmiyor.'
    if 'toplam' in q and normalize(context['column']) != 'toplam':
        return 'İstenen Toplam sütunu yerine başka bir sütun kullanılmış.'
    for column in ('tp', 'yp'):
        if re.search(r'\b' + column + r'\b', q) and 'toplam' not in q and normalize(context['column']) != column:
            return 'İstenen para cinsi sütunuyla kanıt eşleşmiyor.'
    sector = normalize(context['sector'])
    sectors = ('mevduat-kamu', 'mevduat-yerli ozel', 'mevduat-yabanci',
               'kalkinma ve yatirim', 'katilim', 'mevduat', 'sektor')
    sector_question = q.replace(normalize(context['indicator']), '')
    requested_sector = next((s for s in sectors if s in sector_question), 'sektor')
    if sector != requested_sector:
        return 'İstenen banka grubu ile kanıtın sektörü eşleşmiyor.'
    if sector != 'sektor' and sector not in q:
        return 'Sektör toplamı yerine farklı banka grubu kullanılmış.'
    return None


def check(state):
    """No cross-source/previous-answer fallback for an explicit URL question."""
    if not urls(state.question):
        return verifier.check_numbers(state.answer, state.workspace, state.known_numbers), []
    results = {r.id: r for r in [*state.workspace.prior, *state.workspace.results]
               if not r.error and r.output is not None}
    checks, issues = [], []
    for line in state.answer.splitlines():
        if not verifier.extract_numbers(line):
            continue
        cited = set(re.findall(r'[RT]\d+', ' '.join(verifier.CITATION.findall(line))))
        eligible = []
        for rid in cited:
            if rid in results:
                problem = result_problem(state.question, results[rid])
                if problem:
                    issues.append(f'{rid}: {problem}')
                else:
                    result = results[rid]
                    if result.output.extra.get('evidence_context') and result.output.table is not None:
                        # Metadata (period, row numbers) must never verify a financial value.
                        result = replace(result, output=replace(result.output, summary='',
                                         table=result.output.table[['value']]))
                    eligible.append(result)
        workspace = Workspace()
        workspace.results = eligible
        checked = verifier.check_numbers(line, workspace)
        for item in checked:
            if item.verified and monthly_request(state.question) and item.result_id in results:
                result = results[item.result_id]
                context = result.output.extra['evidence_context']
                periods = periods_in(line)
                if periods and context['period'] not in periods:
                    item.verified = False
                    issues.append('Cevapta yazılan dönem kaynak dönemiyle eşleşmiyor.')
                # Require an explicit unit beside each amount; no arbitrary scaling or sign flips.
                match = re.search(re.escape(item.text) + r'\s*(bin|milyon|milyar)?\s*TL\b',
                                  verifier.CITATION.sub('', line.replace('**', '')), re.I)
                scales = {None: 1, 'bin': 1e3, 'milyon': 1e6, 'milyar': 1e9}
                unit = normalize(context['unit']).removesuffix('tl').strip() or None
                values = result.output.table['value']
                if not match or not any(math.isclose(item.value * scales.get((match[1] or '').lower() or None, 1),
                                                     float(v) * scales[unit], rel_tol=1e-6, abs_tol=0.01)
                                        for v in values):
                    item.verified = False
                    issues.append('Sayının birimi veya işareti kaynakla eşleşmiyor: ' + item.text)
            if not item.verified:
                issues.append('Atıf ve kaynak bağlamıyla doğrulanamayan sayı: ' + item.text)
        checks.extend(checked)
    return checks, list(dict.fromkeys(issues))
