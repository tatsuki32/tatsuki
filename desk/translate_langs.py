"""Every language Google Cloud Translation's NMT model lists, code -> English name.

Source: https://docs.cloud.google.com/translate/docs/languages (read 2026-12-28, 194 rows). One code is kept where the page
gives two (he/iw, jv/jw, fil/tl, zh/zh-CN). `fr-FR` is left out: it is the same as `fr`."""
import re

_ROWS = """ab|Abkhaz
ace|Acehnese
ach|Acholi
af|Afrikaans
sq|Albanian
alz|Alur
am|Amharic
ar|Arabic
hy|Armenian
as|Assamese
awa|Awadhi
ay|Aymara
az|Azerbaijani
ban|Balinese
bm|Bambara
ba|Bashkir
eu|Basque
btx|Batak Karo
bts|Batak Simalungun
bbc|Batak Toba
be|Belarusian
bem|Bemba
bn|Bengali
bew|Betawi
bho|Bhojpuri
bik|Bikol
bs|Bosnian
br|Breton
bg|Bulgarian
bua|Buryat
yue|Cantonese
ca|Catalan
ceb|Cebuano
ny|Chichewa (Nyanja)
zh|Chinese
zh-TW|Chinese (Traditional)
cv|Chuvash
co|Corsican
crh|Crimean Tatar
hr|Croatian
cs|Czech
da|Danish
din|Dinka
dv|Divehi
doi|Dogri
dov|Dombe
nl|Dutch
dz|Dzongkha
en|English
eo|Esperanto
et|Estonian
ee|Ewe
fj|Fijian
fil|Filipino (Tagalog)
fi|Finnish
fr|French
fr-CA|French (Canada)
fy|Frisian
ff|Fulfulde
gaa|Ga
gl|Galician
lg|Ganda (Luganda)
ka|Georgian
de|German
el|Greek
gn|Guarani
gu|Gujarati
ht|Haitian Creole
cnh|Hakha Chin
ha|Hausa
haw|Hawaiian
he|Hebrew
hil|Hiligaynon
hi|Hindi
hmn|Hmong
hu|Hungarian
hrx|Hunsrik
is|Icelandic
ig|Igbo
ilo|Iloko
id|Indonesian
ga|Irish
it|Italian
ja|Japanese
jv|Javanese
kn|Kannada
pam|Kapampangan
kk|Kazakh
km|Khmer
cgg|Kiga
rw|Kinyarwanda
ktu|Kituba
gom|Konkani
ko|Korean
kri|Krio
ku|Kurdish (Kurmanji)
ckb|Kurdish (Sorani)
ky|Kyrgyz
lo|Lao
ltg|Latgalian
la|Latin
lv|Latvian
lij|Ligurian
li|Limburgish
ln|Lingala
lt|Lithuanian
lmo|Lombard
luo|Luo
lb|Luxembourgish
mk|Macedonian
mai|Maithili
mak|Makassar
mg|Malagasy
ms|Malay
ms-Arab|Malay (Jawi)
ml|Malayalam
mt|Maltese
mi|Maori
mr|Marathi
chm|Meadow Mari
mni-Mtei|Meiteilon (Manipuri)
min|Minang
lus|Mizo
mn|Mongolian
my|Myanmar (Burmese)
nr|Ndebele (South)
new|Nepalbhasa (Newari)
ne|Nepali
nso|Northern Sotho (Sepedi)
no|Norwegian
nus|Nuer
oc|Occitan
or|Odia (Oriya)
om|Oromo
pag|Pangasinan
pap|Papiamento
ps|Pashto
fa|Persian
pl|Polish
pt|Portuguese
pt-PT|Portuguese (Portugal)
pt-BR|Portuguese (Brazil)
pa|Punjabi
pa-Arab|Punjabi (Shahmukhi)
qu|Quechua
rom|Romani
ro|Romanian
rn|Rundi
ru|Russian
sm|Samoan
sg|Sango
sa|Sanskrit
gd|Scots Gaelic
sr|Serbian
st|Sesotho
crs|Seychellois Creole
shn|Shan
sn|Shona
scn|Sicilian
szl|Silesian
sd|Sindhi
si|Sinhala
sk|Slovak
sl|Slovenian
so|Somali
es|Spanish
su|Sundanese
sw|Swahili
ss|Swati
sv|Swedish
tg|Tajik
ta|Tamil
tt|Tatar
te|Telugu
tet|Tetum
th|Thai
ti|Tigrinya
ts|Tsonga
tn|Tswana
tr|Turkish
tk|Turkmen
ak|Twi (Akan)
uk|Ukrainian
ur|Urdu
ug|Uyghur
uz|Uzbek
vi|Vietnamese
cy|Welsh
xh|Xhosa
yi|Yiddish
yo|Yoruba
yua|Yucatec Maya
zu|Zulu"""
NAMES = dict(r.split("|") for r in _ROWS.split("\n"))
CODE = re.compile(r"[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,4})?")


def ok(code):
    """A well-formed code (es, haw, mni-Mtei). Shape only: other parts of the Desk pass codes that are not in NAMES."""
    return isinstance(code, str) and bool(CODE.fullmatch(code))


def name(code):
    return NAMES.get(code) or NAMES.get(str(code).split("-")[0]) or str(code)
