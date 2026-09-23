"""Read-only monthly report requests, using the same contract as the ingestion pipeline."""
import json
import re

import pandas as pd
import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from kkb_agent.tools.base import Source, Tool, ToolError, ToolOutput

HOME = 'https://www.bddk.org.tr/BultenAylik/tr/Home/Index'
REPORT = 'https://www.bddk.org.tr/BultenAylik/tr/Home/BasitRaporGetir'


class MonthlyArgs(BaseModel):
    year: int | None = Field(None, ge=2000, le=2100, description='Yıl; yoksa sayfanın seçili yılı')
    month: int | None = Field(None, ge=1, le=12, description='Ay; yoksa sayfanın seçili ayı')
    table_no: int = Field(1, ge=1, le=14, description='BDDK tablo numarası; 1 Bilanço, 4 Tüketici Kredileri')
    indicator: str = Field(min_length=2, description='Tam satır adı, örn. Nakit Değerler')
    sector: str = Field('Sektör', description='Dönen banka grubu adı; varsayılan tüm sektör')
    column: str = Field('Toplam', description='Kaynak sütunu: TP, YP veya Toplam')


def normalize(value):
    import unicodedata
    text = unicodedata.normalize('NFKD', str(value).lower().replace('ı', 'i'))
    return ' '.join(''.join(c for c in text if not unicodedata.combining(c)).split())


def selected_period(content):
    soup = BeautifulSoup(content, 'html.parser')
    selected = {}
    for node in soup.select('select'):
        name = (node.get('name') or node.get('id') or '').lower()
        name = {'yilviewmodel.guncelyil': 'yil', 'ayviewmodel.guncelay': 'ay',
                'ddlyil': 'yil', 'ddlay': 'ay'}.get(name, name)
        if name not in ('yil', 'ay'):
            continue
        option = node.select_one('option[selected]')
        if option and str(option.get('value', '')).isdigit():
            selected[name] = int(option['value'])
    if not {'yil', 'ay'} <= selected.keys():
        controls = [{ 'id': n.get('id'), 'name': n.get('name'),
                      'options': [(o.get('value'), o.has_attr('selected')) for o in n.select('option')][:15]}
                    for n in soup.select('select')]
        raise ToolError('Sayfada seçili dönem belirlenemedi. Yıl ve ayı açıkça belirt; güncel ayı tahmin etme. '
                        + json.dumps(controls, ensure_ascii=False)[:1800])
    return selected['yil'], selected['ay']


def parse_report(payload, args, year, month):
    report = payload.get('Json', {})
    if isinstance(report, str):
        report = json.loads(report)
    if payload.get('success') is not True or not report.get('data', {}).get('rows'):
        raise ToolError('BDDK istenen aylık raporu döndürmedi; günlük bülten yerine kullanılamaz.')
    caption = BeautifulSoup(report.get('caption', ''), 'html.parser').get_text(' ', strip=True)
    period = re.search(r'Dönem\s*:\s*(\d{4})/(\d{1,2})(?!\d)', caption, re.I)
    if not period or tuple(map(int, period.groups())) != (year, month):
        raise ToolError('BDDK yanıtının dönemi istekle eşleşmiyor: ' + caption)
    unit = re.search(r'\(([^)]+)\)', caption)
    if not unit or normalize(unit[1]) not in ('tl', 'bin tl', 'milyon tl', 'milyar tl'):
        raise ToolError('Raporun TL birimi doğrulanamadı: ' + caption)
    names = report.get('colNames', [])
    index = next((i for i, name in enumerate(names) if i >= 4 and normalize(name) == normalize(args.column)), None)
    if index is None:
        raise ToolError('İstenen sütun bulunamadı: ' + ', '.join(map(str, names[4:])))
    matches = []
    for row in report['data']['rows']:
        cell = row.get('cell', [])
        if len(cell) <= index:
            continue
        # Ignore source footnote stars, but never fuzzy-match a different indicator.
        label = str(cell[2]).rstrip('* ').strip()
        if normalize(cell[0]) == normalize(args.sector) and normalize(label) == normalize(args.indicator):
            matches.append((cell, label))
    if len(matches) != 1:
        labels = list(dict.fromkeys(str(r.get('cell', ['', '', ''])[2]) for r in report['data']['rows']))
        raise ToolError('Gösterge/sektör tek bir satırla eşleşmedi. Mevcut satırlar: ' + '; '.join(labels)[:1800])
    cell, label = matches[0]
    from kkb_agent.tools.documents import parse_number
    value = parse_number(str(cell[index])) if isinstance(cell[index], str) else cell[index]
    if not isinstance(value, (int, float)) or not pd.notna(value):
        raise ToolError('İstenen hücre sayısal değil.')
    metadata = {'indicator': label, 'frequency': 'monthly', 'period': f'{year:04d}-{month:02d}',
                'sector': cell[0], 'column': names[index], 'unit': unit[1], 'url': HOME}
    table = pd.DataFrame([{**metadata, 'value': value}])
    return ToolOutput(summary=caption + '\n' + json.dumps(metadata, ensure_ascii=False), table=table,
                      untrusted=True, sources=[Source('BDDK Aylık Bülten', caption, HOME)],
                      extra={'evidence_context': metadata, 'request': {'year': year, 'month': month,
                                                                     'table_no': args.table_no}})


def read_monthly(args, workspace):
    from kkb_agent.tools.web import check_public_url
    year, month = args.year, args.month
    if (year is None) != (month is None):
        raise ToolError('Yıl ve ay birlikte verilmelidir.')
    if year is None:
        year, month = selected_period(home_page())
    check_public_url(REPORT)
    form = [('tabloNo', str(args.table_no)), ('yil', str(year)), ('ay', str(month)), ('paraBirimi', 'TL')]
    form += [('taraf', str(p)) for p in range(10001, 10011)]
    try:
        payload = json.loads(post_report(form))
    except ValueError as error:
        raise ToolError(f'BDDK aylık raporu okunamadı ({type(error).__name__}); değer doğrulanamadı.') from None
    return parse_report(payload, args, year, month)


def home_page():
    """The bulletin's start page; through a browser when the site refuses plain connections."""
    from kkb_agent.tools import documents
    from kkb_agent.tools.web import check_not_blocked, check_public_url, download
    try:
        content, _, _ = download(HOME)
    except Exception:
        try:
            html, _ = documents.render_page(HOME, check_public_url)
        except Exception as error:
            raise ToolError(f'BDDK aylık bülten sayfası açılamadı ({type(error).__name__}).') from None
        content = html.encode('utf-8')
    check_not_blocked(content.decode('utf-8', 'ignore'), HOME)
    return content


def post_report(form):
    """The report request. bddk.org.tr drops some networks' plain TLS connections (SSLError); the same
    request then goes from inside a Chromium page, the way read_url falls back to the browser."""
    from kkb_agent.tools import documents
    from kkb_agent.tools.web import MAX_BYTES, TIMEOUT, USER_AGENT, check_public_url
    try:
        with requests.post(REPORT, data=form, timeout=TIMEOUT, stream=True, allow_redirects=False,
                           headers={'User-Agent': USER_AGENT, 'Referer': HOME}) as response:
            if response.status_code != 200:
                raise ToolError(f'BDDK aylık rapor isteği HTTP {response.status_code}; aylık değer doğrulanamadı.')
            chunks, size = [], 0
            for chunk in response.iter_content(64000):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ToolError('BDDK yanıtı boyut sınırını aştı.')
                chunks.append(chunk)
            return b''.join(chunks)
    except requests.RequestException as network_error:
        try:
            body = documents.browser_post(REPORT, form, check_public_url, HOME)
        except Exception:
            raise ToolError(f'BDDK aylık raporu okunamadı ({type(network_error).__name__}; tarayıcıyla da '
                            'açılamadı); değer doğrulanamadı.') from None
        if len(body) > MAX_BYTES:
            raise ToolError('BDDK yanıtı boyut sınırını aştı.')
        return body

TOOL = Tool('read_bddk_monthly', 'Web URL Agent Tool',
            'BDDK etkileşimli AYLIK tablosunu sorgular; gösterge, dönem, sektör, sütun ve TL birimini doğrular. '
            'Dönem verilmezse sayfanın seçili dönemini kullanır. Günlük bültene geçmez. BDDK aylık '
            'bülteninin değerleri için bunu kullan: ana sayfayı açmak ya da görmek formu sorgulamaz.',
            MonthlyArgs, read_monthly)
