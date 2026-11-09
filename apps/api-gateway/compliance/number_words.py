"""Number words in the launch languages, used to spot digits written as words (FR-13).

This is a copy of the word table in ``apps/voice-orchestrator/pipeline/number_normalizer.py``
(``_MORPHS``, taken at commit cadb922), reduced to how many digits each word can stand for. The two
apps ship as separate deployables, so the gateway cannot import the worker's code. A test in
``tests/test_masked_summary.py`` fails if the tables drift, and says which words to add here.

Only digit-yield matters here: a word worth one digit (nine, नौ, తొమ్మిది), two digits (ninety,
नब्बे, తొంభై), three (the Telugu fused hundreds) or none (a scale word or fraction such as lakh or
half, which adds no digit a phone number could be read from).
"""

from __future__ import annotations

from compliance.summary_vocabulary import canon_word

_ONE_DIGIT_WORDS = """
aaru aath aidhu aidu aru ath ayedu ayidhu ayidu chaar chah char cheh chhah chhe chhey do eadu
eanimidi edu eedu eight ek enimidi enmidi five four moodu moudu mudu naalugu nalugu nau nine oh oka
okadi okati okka okkati one paanch panch rendu saat sat seven shoonya shunya sifar sifr six sunna
sunnaa sunya teen thommidi three tin tommidi two yedu yenimidi zero आठ इक एक चार छः छह छे छै तीन दो
नौ पाँच पांच शून्य सात सिफर सिफ़र सुन्ना అయిదు ఆరు ఎనిమిది ఏడు ఐదు ఒక ఒకటి ఒకే ఒక్క ఒక్కటి తొమ్మిది
నాలుగు మూడు రెండు సప్తము సున్న సున్నా
"""

_TWO_DIGIT_WORDS = """
adasath adataalees adatees adatis adsath adtaalees adtaalis adtalees adtalis adtees adtis aravai
aravayi aravayyi arsath artalis artees artis aruvai assee assi athaais athaanave athaanve athaarah
athaasi athaavan athaees athahattar athais athanave athanve athara atharah athasi athattar athavan
athawan athhattar aththarah atthaais atthaanabe atthaanave atthaanve atthaarah atthaasee atthaasi
atthaavan atthaees atthais atthanave atthanbe atthanve atthara atthasi atthavan atthawan baais
baanabe baanave baanbe baansath baanve baara baarah baasath baavan baawan baees bahattar bais banave
banve bara barah basath battees battis bavan bawan bayaalees bayaalis bayaasee bayaasi bayalees
bayalis bayanve bayasi bees bis byaalees byaasi byalis byasi chaalees chaalis chabbees chabbis
chaitis chalees chalis chappan chattees chattis chaubees chaubis chauda chaudaah chaudah chaudha
chauhattar chaunsath chauntees chauntis chauraanabe chauraanave chauraanve chauraasee chauraasi
chauranave chauranbe chauranve chaurasi chausath chautees chautis chauvaalees chauvaalis chauvalees
chauvalis chauvan chauwan chavaalees chavaalis chavalees chavalis chhabbees chhabbis chhabees
chhappan chhattees chhattis chhayalees chhihattar chhiyaalees chhiyaalis chhiyaanabe chhiyaanave
chhiyaanve chhiyaasath chhiyaasee chhiyaasi chhiyalees chhiyalis chhiyanave chhiyanbe chhiyanve
chhiyasath chhiyasi chihattar chiyaanave chiyaasi chiyalis chiyanave chiyanve chiyasath chiyasi
chuhattar das debbai debbay debbayi debbayyi dozen dus ebai ebhai eighteen eighty eleven enabai
enabhai enabhayyi enbai eravai fifteen fifty forty fourteen fourty gyaara gyaarah gyara gyarah
ikahattar ikahttar ikanve ikasaath ikasath ikasi ikataalees ikatees ikattees ikattis ikavan ikhattar
ikkees ikkis ikkyasi ikkyawan iksath iktaalees iktaalis iktalees iktalis iktees iktis ikyaanabe
ikyaanave ikyaanve ikyaasee ikyaasi ikyaavan ikyaawan ikyanave ikyanbe ikyanve ikyasi ikyavan
ikyawan iravai iravay iravayi iravayyi iruvai muppai muppay muppayi muppayyi mupphai nabbe nabe
nalabai nalabhai nalabhayyi nalubhai navaasee navaasi navasi navve nawasi nineteen ninety ninyaanabe
ninyaanave ninyaanve ninyanave ninyanbe ninyanve pachaanabe pachaanave pachaanve pachaas pachaasee
pachaasi pachahatar pachanave pachanbe pachanve pachapan pachas pachasi pachattar pachchees pachchis
pachees pachhattar pachhis pachis pachpan padahaaru padaharu padahedu padahenu padakondu padakundu
padamoodu padamudu padaru paddenimidi paddhenimidi padhahaaru padhaharu padhahenu padhakondu
padhamoodu padhamudu padhdhenimidi padhi padhihedu padhihenu padhnaalugu padhnalugu padi padihayidu
padihedu padihenu padnaalugu padnalugu padunaalugu padunalugu padunayidu padunenimidi painsath
paintaalees paintaalis paintalees paintalis paintees paintis paisath paitalis paitees paitis
panchaanabe panchaanave panchaanve panchanave panchanbe panchanve pandhommidi pandhra pandhrah
pandomidi pandommadi pandommidi pandra pandrah pannendu pantommidi saath sadasath sadsath
saintaalees saintaalis saintalees saintalis saintees saintis saitalis saitees saitis sarsath sataais
sataanave sataasi sataavan sataees satahattar satasi satattar satavan sath sathattar satra satrah
sattaais sattaanabe sattaanave sattaanve sattaasee sattaasi sattaavan sattaawan sattaees sattais
sattanave sattanbe sattanve sattar sattasi sattavan sattawan sattrah seventeen seventy sixteen sixty
sola solah taintaalees taintaalis taintalees taintalis taintees taintis taitis teees tees tehrah
teis ten tera teraah terah tetalis tetees tetis teyees teyis thirteen thirty thombai thombhai
tihattar tiraanabe tiraanave tiraanve tiraasee tiraasi tiranave tiranbe tiranve tirapan tirasi
tirepan tiresath tirpan tirsath tis tombai tombhai tombhayyi twelve twenty unaasee unaasi unachaas
unachas unahattar unahttar unasath unasi unataalees unatalis unatees unatis unattar unchaas unchas
unees unhattar unis unnasi unnatis unnees unnis unsath untaalees untaalis untalees untalis untees
untis unyaasi unyasi yaabai yaabhai yabai yabhai अट्ठाइस अट्ठाईस अट्ठानबे अट्ठानवे अट्ठारह अट्ठावन
अट्ठासी अठहत्तर अठाईस अठानबे अठानवे अठारह अठावन अठासी अड़तालीस अड़तीस अड़सठ अढ़तीस अस्सी इकतालीस
इकतीस इकत्तीस इकसठ इकहत्तर इकानवे इकावन इकासी इकीस इक्कीस इक्यानबे इक्यानवे इक्यावन इक्यासी उनचास
उनतालीस उनतीस उनसठ उनहत्तर उनासी उन्चास उन्तालीस उन्तीस उन्नासी उन्नीस उन्यासी उन्सठ उन्हत्तर ग्यारह
चवालीस चव्वन चालीस चौंतीस चौंसठ चौदह चौबीस चौरानबे चौरानवे चौरासी चौवन चौवालीस चौहत्तर छतीस छत्तीस
छप्पन छब्बीस छयालिस छयालीस छियानबे छियानवे छियालीस छियासठ छियासी छिहत्तर तिरपन तिरसठ तिरानबे तिरानवे
तिरासी तिरेपन तिहत्तर तीस तेंतालीस तेंतीस तेइस तेईस तेतीस तेरह तैंतालीस तैंतीस तैतालीस दस नब्बे
नवासी नव्वे निनानवे निन्यानबे निन्यानवे पंचानबे पंचानवे पंदरह पंद्रह पचपन पचहतर पचहत्तर पचानबे
पचानवे पचास पचासी पच्चीस पछत्तर पन्द्रह पैंतालीस पैंतीस पैंसठ बतीस बत्तीस बयानवे बयालीस बयासी बहत्तर
बाइस बाईस बानबे बानवे बारह बावन बासठ बिरासी बीस सड़सठ सतत्तर सतहत्तर सताइस सताईस सतानवे सतावन सतासी
सत्तर सत्तरह सत्ताइस सत्ताईस सत्तानबे सत्तानवे सत्तावन सत्तासी सत्रह सरसठ साठ सैंतालीस सैंतीस सोलह
అరవయ్యి అరవై అరువై అష్టాదశము ఇరవయి ఇరవయ్యి ఇరవై ఇరువది ఎనబై ఎనభయ్యి ఎనభై ఏకాదశము ఏబది ఏబై ఏభై
చతుర్దశము డెబ్బయి డెబ్బయ్యి డెబ్బై డెబ్భై తొంబై తొంభయ్యి తొంభై త్రయోదశము త్రింశత్తు దెబ్బై ద్వాదశము
నలబై నలభయ్యి నలభై నలుబది పండ్రెండు పంతొమ్మిది పందొమ్మది పందొమ్మిది పదకుండు పదకొండు పదమూడు పదహారు
పదహేను పదారు పది పదియేడు పదిహేడు పదిహేను పదిహైదు పదునయిదు పదునాలుగు పదునెనిమిది పదునొకండు
పద్దెనిమిది పద్ధెనిమిది పద్నాలుగు పధ్ధెనిమిది పధ్నాలుగు పన్నెండు ముప్పది ముప్పయి ముప్పయ్యి ముప్పై
ముప్ఫై యాబై యాభై వింశతి
"""

_THREE_DIGIT_WORDS = """
aarondala aarondalu aidondala aidondalu ayidondala ayidondalu edondala edondalu enimidondala
enimidondalu lakshanara lakshannara moodondala moodondalu mundondala mundondalu naalugondala
naalugondalu nalugondala nalugondalu nooru noota nootaa nuru nuta rendondala rendondalu tommidondala
tommidondalu veyyinnara అయిదొందల అయిదొందలు ఆరొందల ఆరొందలు ఎనిమిదొందల ఎనిమిదొందలు ఏడొందల ఏడొందలు
ఏడ్నూరు ఐదొందల ఐదొందలు తొమ్మన్నూరు తొమ్మిదొందల తొమ్మిదొందలు నాలుగొందల నాలుగొందలు నూట నూటా నూరు మున్నూరు
మూడొందల మూడొందలు రెండొందల రెండొందలు లక్షన్నర వెయ్యిన్నర
"""

_ZERO_DIGIT_WORDS = """
aadha aadhe aadhi aarunnara adha adhaai adhai aidhunnara aidunnara ara arab ardha artha arunnara
ayedunnara ayidhunnara ayidunnara billion billions chauthaai chauthai crore crores dedh derh dhaai
dhaaii dhaee dhai dhaii eadunnara eanimidinnara edunnara eedunnara enimidinnara enmidinnara hajaar
hajar half hazaar hazar hundred hundreds karod karor kharab koti kotla kotlu laakh laakhs lac lacha
lachalu lacs lakh lakhs laksa laksala laksalu laksha lakshaa lakshala lakshalu million millions
moodunnara moudunnara mudunnara muppaavu muppavu naalugunnara nalugunnara okadinnara okannara
okatinnara okkannara okkatinnara paav paavu padakondunnara padakundunnara padhakondunnara padhinnara
padinnara pannendunnara pao paun pauna paune pav pone quarter rendunnara saade saadhe saarhe sade
sadhe sagam sagamu sarhe sau sava savaa sawa sawaa thommidinnara thousand thousands tihaai tihai
tommidinnara vanda vandaa vandala vandalu vandha vandhala vandhalu vela velaa velu veyi veyyi yedunnara
yenimidinnara अढ़ाई अरब आधा आधी आधे करोड करोड़ खरब चौथाई डेढ डेढ़ ढाई तिहाई पाव पोने पौन पौना पौने
मिलियन लाख शत सवा सहस सहस्त्र सहस्र साढ़े साढे सौ हज़ार हजार అయిదున్నర అర అర్థ అర్ధ అర్ధము ఆరున్నర
ఎనిమిదిన్నర ఏకాదశమున్నర ఏడున్నర ఐదున్నర ఒకటిన్నర ఒకన్నర ఒకేన్నర ఒక్కటిన్నర ఒక్కన్నర కోటి కోటీ కోట్ల
కోట్లు తొమ్మిదిన్నర ద్వాదశమున్నర నాలుగున్నర పండ్రెండున్నర పదకుండున్నర పదకొండున్నర పదిన్నర
పదునొకండున్నర పన్నెండున్నర పావు మిలియన్ ముప్పావు మూడున్నర రెండున్నర లక్ష లక్షల లక్షలు లక్షా వంద వందల
వందలు వందా వెయ్యి వేయి వేల వేలా వేలు శతము సగం సగము సప్తమున్నర సహస్రము
"""


def _table() -> dict[str, int]:
    table: dict[str, int] = {}
    for words, digits in (
        (_ONE_DIGIT_WORDS, 1),
        (_TWO_DIGIT_WORDS, 2),
        (_THREE_DIGIT_WORDS, 3),
        (_ZERO_DIGIT_WORDS, 0),
    ):
        for word in words.split():
            table[canon_word(word)] = digits
    return table


_DIGIT_YIELD = _table()

# Spoken multipliers for the next digit: "double nine" is two digits, "triple five" is three.
# Roman and native-script spellings, as callers say them on phone numbers.
DIGIT_MULTIPLIERS: dict[str, int] = {
    canon_word(word): times
    for word, times in (
        ("double", 2),
        ("dabal", 2),
        ("dubble", 2),
        ("डबल", 2),
        ("డబుల్", 2),
        ("triple", 3),
        ("tripal", 3),
        ("trible", 3),
        ("ट्रिपल", 3),
        ("ట్రిపుల్", 3),
    )
}


def digit_yield(word: str) -> int | None:
    """Digits this word stands for, or None if it is not a number word.

    ``word`` must already be in ``canon_word`` form.
    """
    return _DIGIT_YIELD.get(word)
