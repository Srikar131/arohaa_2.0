"""Closed vocabulary for the one-line owner summary (FR-13).

A word may appear in a summary line only if it is listed here or is part of a term the tenant
itself supplied (a Fact-Graph item or policy name). This is what makes the line safe against
names: a deny-list of names can never be complete, an allow-list of ordinary words can.

Rules for changing this file:

1. Only common words a one-line call summary needs. Never a personal name or surname, a place
   name, an honorific, a number word, or a first-person pronoun. First-person forms are left out
   on purpose, so a verbatim transcript fragment cannot pass.
2. Words that double as personal names stay out even when they are ordinary English ("will",
   "may", "bill", "mark", "rose", "hope", "grace", "joy", "baby", "june", "august"). A test holds
   the list of names checked against this vocabulary.
3. Add every word in its native script first, then its common Roman spelling.

Status: the Hindi and Telugu lists have not been reviewed by a native speaker. A wrong entry can
only wrongly accept or refuse an ordinary word, because digits, names and identifiers are checked
by separate rules, but the lists and the generic lines still need that review before go-live.
"""

from __future__ import annotations

import unicodedata


def canon_word(word: str) -> str:
    """The form every vocabulary lookup uses: NFKC, invisible characters removed, case-folded."""
    composed = unicodedata.normalize("NFKC", word)
    visible = "".join(char for char in composed if unicodedata.category(char) != "Cf")
    return visible.casefold()


def _words(block: str) -> frozenset[str]:
    return frozenset(canon_word(word) for word in block.split())


_ENGLISH = _words(
    """
    a about accept accepted accepting accepts access account accounts active add added address
    addresses admission admissions advance advised after afternoon afternoons again agreed ahead ai
    all allowed already also alternate always am amount amounts an and another answer answered
    answers any anyone anything appointment appointments approval approve approved are aren't
    around arrive arrived as ask asked asking asks assist assistance at attend attendance available
    availability away back bad balance bank based basic batch batches be because been before begin
    behalf being below besides better between billing blocked book booked booking bookings both
    branch branches break bring busy but buy buying by call callback callbacks called caller
    caller's callers calling calls came can can't cancel canceled cancellation cancelled
    cancelling cannot card cards care carry case cases cash cashback cashless center centers centre
    centres certificate certain change changed changes changing charge charged charges check
    checked checking checkup child children choose claim claims class classes clear clinic clinics
    close closed closes closing coaching collect collection come comes coming comment comments
    company complain complained complaining complains complaint complaints complete completed
    concern concerns confirm confirmation confirmations confirmed confirming confirms connect
    connected consider consult consultant consultation consultations consulted contact contacted
    continue convenient correct cost costs could couldn't counter course courses cover covered
    coverage covers credit current currently customer customer's customers daily damage damaged
    date dates day days deal debit decide decided delay delayed delays deliver delivered delivery
    demand demo demos dental department departments deposit describe detail details did didn't
    difference different difficult direct directions directly discharge discount discounted
    discounts discuss discussed dispatch dispatched distance do doctor doctor's doctors document
    documents does doesn't doing done don't door doubt doubts down drop due during each earlier
    early easy either else email emails emergency emi emis employee employees end ended ending
    enough enquire enquired enquires enquiries enquiry enroll enrolled enrollment entry equipment
    estimate even evening evenings every everyone everything exact exactly exam exams example
    except exception exceptions exchange existing expect expected expense expenses expert experts
    expiry extend extended extra facilities facility fail failed fast faster fee feedback fees file
    files fill final finally find fine finish finished first fix fixed flexible follow followed
    following followup food for forget forgot form forms forward forwarded found free fresh friday
    fridays from front full fully further future general generally get gets getting give given
    gives giving go goes going gone good got group groups gst guidance guide had hand handle
    handled happen happened has hasn't have haven't having he health hello help helped helpful
    helping helps her here hi high higher him his holiday holidays home hospital hospitals hour
    hourly hours how however idea if immediate immediately important in include included includes
    including incorrect increase individual info inform informed information initial inquire
    inquired inquiries inquiry inside inspection instalment instalments installment installments
    instead institute institutes instruction instructions insurance insured interest interested
    internet into invoice invoices involved is isn't issue issued issues it item items its itself
    job join joined joining just keep kept kind know known lab labs last late later latest least
    leave leaving left less let level like likely limit limited line link list listed little live
    local location locations long longer look looking looks lost lot low lower made main maintain
    make makes making manage manager managers many match matter maybe mean means medical medicine
    medicines medium meet meeting meetings member members mention mentioned message messages method
    middle might minimum minute minutes missed missing mode modes modify moment monday mondays
    money month monthly months more morning mornings most mostly move moved much must near nearby
    nearest necessary need needed needing needs negative never new next night nights no none normal
    not note nothing notice notified notify now number numbers of off offer offered offering offers office
    officer offices often ok okay old on once online only open opened opening opens operate
    operation operations operator option optional options or order ordered ordering orders original
    other others otherwise out outside over overall owner owners own package packages page paid
    parcel parking part partial particular pass passed past patient patient's patients pay payable
    paying payment payments pays pending people per percent percentage period permission person
    personal pharmacy phone phones photo pick picked pickup place placed places plan plans please
    plus point policies policy poor portal possible post postpone postponed postponing practice
    prefer preference preferred prepaid prescription present previous price prices pricing print
    printed prior priority private problem problems procedure procedures process processed
    processing product products professional program programme programs progress promise promised
    proof proper properly provide provided provider providers provides providing public purchase
    purchased purpose put quality quantity queries query question questions queue quick quickly
    quotation quotations quote quoted raised rate rates rather reach reached reaching read ready real
    really reason reasons receipt receipts receive received receiving recent recently recommend
    record recorded records reduce reduced reduction refer reference referred refund refunded
    refunds regarding register registered registration regular reimbursement reject rejected
    related release relevant remain remaining remember remind reminder reminders remote remove
    removed renew renewal repair repaired repairs repeat replace replaced replacement replied reply
    report reported reporting reports representative request requested requesting requests require
    required requirement requirements requires reschedule rescheduled rescheduling reserve reserved
    resolve resolved respond responded response rest restart result results resume return returned
    returning returns review reviewed right risk room rooms rs rule rules run running safe safety
    said sale sales same sample samples satisfied saturday saturdays save saved say saying says scan
    scans schedule scheduled schedules scheduling scheme schemes school schools search second section
    secure security see seeing seek seeking seems seen select selected sell send sending sends sent
    separate serve service services session sessions set setup several share shared she shift
    shifted shifting shipment shipped shipping shop shops short should show showed showing shown
    shows shut sick side sign signed similar simple since single site situation size slot slots slow
    small so software sold some someone something sometimes soon sorry sort speak speaking special
    specialist specialists specific specify spoke staff stage standard start started starting starts
    state stated status stay step still stock stop stopped store stored stores straight student
    students studies study submit submitted subscribe subscription success successful such suggest
    suggested suggestion suitable summary sunday sundays supply support supposed sure surgeon surgery
    switch system take taken takes taking talk talked talking task tax taxes teacher teachers team
    teams technical telephone tell telling tells term terms test tested testing tests text than thank
    thanks that the their them themselves then there therefore these they thing things think this
    those though through thursday thursdays ticket tickets till time timely times timing timings to
    today together told tomorrow tonight too took top total touch towards track tracked tracking
    training transaction transactions transfer transferred travel treat treated treatment treatments
    trial tried tries true try trying tuesday tuesdays tuition turn turned turns type types typical
    unable under understand understood unit units unless unlisted until up update updated updates
    updating upgrade upi upon urgent urgently usage use used useful user users uses using usual
    usually valid validity value various verification verified verify verifying very via video view
    visit visited visiting visits voice wait waited waiting walk want wanted wanting wants warranty
    was wasn't way ways website wednesday wednesdays week weekday weekdays weekend weekends weekly
    weeks welcome well went were weren't what whatever whatsapp wheelchair when whenever where whether
    which while who whole whom whose why wish wished wishes with within without won't word words work
    worked working works worried would wouldn't wrong x-ray xray year yearly years yes yesterday yet
    you your yours yourself
    o'clock pm
    """
)

_HINDI_NATIVE = _words(
    """
    ग्राहक ग्राहकों कॉलर मरीज़ मरीज मरीज़ों मरीजों व्यक्ति लोग लोगों डॉक्टर डॉक्टरों स्टाफ टीम मैनेजर दुकान दुकानों
    क्लिनिक अस्पताल ऑफिस दफ़्तर दफ्तर संस्थान कोचिंग स्कूल छात्र छात्रों शिक्षक टीचर कक्षा बैच कोर्स परीक्षा
    दाखिला एडमिशन कीमत दाम मूल्य शुल्क फीस फ़ीस रेट भाव छूट डिस्काउंट ऑफर पैकेज प्लान योजना बीमा
    इंश्योरेंस कैशलेस पार्किंग व्हीलचेयर सेवा सेवाएं सेवाएँ सेवाओं इलाज उपचार परामर्श जांच जाँच टेस्ट रिपोर्ट स्कैन
    एक्स-रे ऑपरेशन सर्जरी दवा दवाई दवाइयां दवाइयाँ अपॉइंटमेंट समय टाइम टाइमिंग घंटे आज कल परसों सुबह दोपहर
    शाम रात सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार छुट्टी छुट्टियां नकद नकदी कैश कार्ड ऑनलाइन
    यूपीआई ईएमआई उधार क़िस्त किस्त किश्त रसीद जीएसटी टैक्स कर पता लोकेशन जगह स्थान शाखा ब्रांच पार्सल
    डिलीवरी ऑर्डर आर्डर रिफंड वापसी भुगतान पेमेंट शिकायत समस्या दिक्कत परेशानी सवाल प्रश्न जानकारी विवरण
    स्थिति अपडेट पुष्टि बुकिंग कॉलबैक कॉल फोन फ़ोन नंबर वेबसाइट व्हाट्सएप लिंक संदेश मैसेज होम विजिट मदद
    सहायता अनुमति निर्णय जवाब जरूरत ज़रूरत समाप्त सारांश
    पूछा पूछी पूछे पूछना पूछने पूछ पूछताछ चाहते चाहती चाहता चाहिए जानना जानने बताया बताएं बताइए बताओ कहा
    किया की करना करने करें करेंगे करवाना करवाया रद्द बदलना बदलने बदलाव उपलब्ध खुला खुली खुले बंद स्वीकार
    स्वीकृत मिलेगा मिलेगी मिलेंगे मिला मिली मिले मिलना मिलने देना देने दिया दी लेना लेने लिया ली आना आने आए
    आएंगे आया जाना जाने गया गई गए हैं है था थी थे हो होगा होगी होंगे होने हुआ हुई हुए रहा रही रहे सकते सकती
    सकता सकें सका लगेगा लगेगी बात बोला बोली वापस आगे खोलें ऐसा जिसकी विशेष पहुंच
    ने का के को से में पर और या कि क्या कब कहां कहाँ कैसे क्यों कितना कितनी कितने कौन किस यह वह ये वो इस
    उस इन उन इसके उसके इसका उसका इसकी उसकी एक कुछ सभी सब कोई किसी नहीं हां हाँ भी ही तो बारे लिए साथ
    बिना अलावा दौरान तक बाद पहले फिर अभी आप आपकी आपका आपके उनका उनकी उनके उन्होंने कृपया धन्यवाद
    नमस्ते बहुत ज्यादा ज़्यादा कम अधिक दूसरा दूसरी दूसरे नया नई नए पुराना पुरानी पूरा पूरी जल्दी जल्द देर बाकी
    """
)

_HINDI_ROMAN = _words(
    """
    grahak mareez mareej marij mareezon vyakti log logon dukaan dukan dukaanon daam keemat kimat
    shulk bhav chhoot chhut beema bima ilaj ilaaj upchaar paramarsh jaanch janch dawa dawai dawaiyan
    samay waqt aaj kal parson subah dopahar shaam raat somvar mangalvar budhvar guruvar shukravar
    shanivar ravivar chhutti chhuttiyan naqad nakad nakadi udhaar udhar kist kisht qist rasid pata
    jagah sthan shakha wapsi bhugtan shikayat samasya dikkat pareshani sawal sawaal prashn jaankari
    janakari vivaran sthiti pushti sandesh madad sahayata anumati nirnay jawab jawaab zaroorat jarurat
    poocha pucha puchha poochha pooche puche poochna puchna poochne puchne pooch puch poochtaach chahte
    chahti chahta chahiye jaanna janna jaanne janne bataya batana batane bataye batao bataiye kaha
    kiya karna karne kare karen karein karenge karwana karwaya kar radd badalna badalne badlav uplabdh
    upalabdh khula khuli khule band sweekar swikar milega milegi milenge mila mili mile milna milne
    dena dene diya lena lene liya aana aane aaye aayenge aaya jaana jane gaya gayi gaye hain hai tha
    thi the ho hoga hogi honge hone hua hui hue raha rahi rahe sakte sakti sakta sake saka lagega
    lagegi baat bola boli wapas aage kholen khole aisa vishesh pahunch
    ne ka ke ko se mein par aur ya ki kya kab kahan kahaan kaise kyun kyu kyon kitna kitni kitne
    kaun kis yeh ye woh wo vo is us in un iske uske iska uska iski uski ek kuch sabhi sab koi kisi
    nahi nahin haan bhi hi to baare bare liye saath sath bina alawa dauran tak baad pehle phir abhi
    aap aapka aapki aapke unka unki unke unhone kripya dhanyawad dhanyavad bahut zyada jyada kam
    adhik dusra doosra dusri doosri dusre doosre naya nayi naye purana purani pura poora puri poori
    jaldi jald der baaki baki
    """
)

_TELUGU_NATIVE = _words(
    """
    కస్టమర్ కస్టమర్లు కాలర్ రోగి రోగులు పేషెంట్ పేషెంట్లు వ్యక్తి మనిషి యజమాని ఓనర్ డాక్టర్ డాక్టర్లు వైద్యుడు
    సిబ్బంది స్టాఫ్ టీమ్ మేనేజర్ దుకాణం షాప్ క్లినిక్ ఆసుపత్రి హాస్పిటల్ ఆఫీస్ కార్యాలయం కోచింగ్ స్కూల్
    విద్యార్థి విద్యార్థులు టీచర్
    ధర ధరలు ఖరీదు రేటు రేట్లు ఫీజు ఫీజులు చార్జీలు ఛార్జీలు డిస్కౌంట్ తగ్గింపు ఆఫర్ ప్యాకేజీ ప్యాకేజ్
    ఇన్సూరెన్స్ బీమా క్యాష్లెస్ పార్కింగ్ వీల్చెయిర్ హోమ్ విజిట్ ఇంటి సందర్శన సేవ సేవలు చికిత్స ట్రీట్మెంట్
    పరీక్ష పరీక్షలు టెస్ట్ రిపోర్ట్ రిపోర్టు స్కాన్ ఎక్స్రే ఆపరేషన్ సర్జరీ మందు మందులు అపాయింట్మెంట్ సమయం
    టైమింగ్స్ ఈరోజు ఇవాళ రేపు నిన్న ఉదయం మధ్యాహ్నం సాయంత్రం రాత్రి సోమవారం మంగళవారం బుధవారం గురువారం
    శుక్రవారం శనివారం ఆదివారం సెలవు సెలవులు నగదు క్యాష్ కార్డు ఆన్లైన్ యూపీఐ ఈఎంఐ అప్పు ఉధార్ వాయిదా
    బిల్లు రసీదు జీఎస్టీ పన్ను అడ్రస్ చిరునామా లొకేషన్ బ్రాంచ్ డెలివరీ ఆర్డర్ రీఫండ్ తిరిగి పేమెంట్ చెల్లింపు
    ఫిర్యాదు సమస్య ప్రశ్న ప్రశ్నను ప్రశ్నలు సందేహం సమాచారం వివరాలు వివరాల స్థితి అప్డేట్ ధృవీకరణ నిర్ధారణ
    బుకింగ్ కాల్బ్యాక్ కాల్ ఫోన్ నంబర్ నెంబర్ వెబ్సైట్ వాట్సాప్ లింక్ సందేశం మెసేజ్ కోర్సు క్లాస్ బ్యాచ్ ప్రవేశం
    అడ్మిషన్ సహాయం సహాయము అనుమతి నిర్ణయం సమాధానం ప్రత్యేక సారాంశం ముగిసింది అని
    అడిగారు అడిగింది అడిగాడు అడిగిన అడుగుతున్నారు అడగడం కావాలి కావాలని కోరారు కోరుతున్నారు
    కోరుకుంటున్నారు తెలుసుకోవాలి తెలుసుకోవాలని చెప్పారు చెప్పండి చెప్పింది చేశారు చేయాలి చేయాలని చేయండి
    చేయమని రద్దు మార్చాలి మార్పు ఉంది ఉందా ఉన్నాయా ఉన్నారు ఉన్నాయి లేదు లేదా లేవు అవుతుంది అవుతుందా
    అందుబాటులో తెరిచి మూసి అంగీకరిస్తారా అంగీకరిస్తారు ఇస్తారా ఇస్తారు ఇవ్వాలి ఇవ్వడానికి తీసుకుంటారా
    తీసుకోవాలి చేయగలరా వస్తారు వస్తారా రావాలి వచ్చారు వెళ్ళాలి మాట్లాడాలి మాట్లాడాలని మాట్లాడండి కలవాలి
    తెరవండి నిర్ధారించలేకపోయింది
    గురించి కోసం నుండి నుంచి లో కి కు తో మీద పైన కింద వరకు తర్వాత ముందు మరియు కానీ అయితే ఒక కొన్ని ఏ ఏమి
    ఏది ఎప్పుడు ఎక్కడ ఎలా ఎందుకు ఎంత ఎన్ని ఎవరు ఈ ఆ ఇది అది అవును కాదు కూడా మాత్రమే ఇంకా దయచేసి
    ధన్యవాదాలు నమస్కారం మీ మీకు మీరు వారు వారి వారికి చాలా ఎక్కువ తక్కువ కొత్త పాత పూర్తి వేరే ఇతర
    """
)

_TELUGU_ROMAN = _words(
    """
    gurinchi kosam nundi nunchi lo ku tho meeda vaaru vaari vaariki meeru mee meeku oka okka koncham
    emi emiti enti eppudu ekkada ela enduku enta entha enni evaru ee aa idi adi avunu kaadu kuda
    matrame inka dayachesi dhanyavaadalu namaskaram chala ekkuva takkuva kotha patha poorti vere
    itara adigaru adigindi adigadu adigina aduguthunnaru adagadam kavali kaavali kavalani kaavalani
    korutunnaru korukuntunnaru telusukovali telusukovalani cheppandi cheppindi chepparu chesaru
    cheyali cheyalani cheyandi raddu marchali marpu undi unda unnaya unnaru unnayi ledu leda levu
    avutundi avutunda andubatulo terichi moosi angikaristara angikaristaru istara istaru ivvali
    tisukuntara tisukovali cheyagalara vastaru vastara ravali vachcharu vellali matladali matladalani
    matladandi kalavali teravandi
    dharalu rate retlu phiju charjeelu thaggimpu taggimpu sevalu chikitsa pariksha mandu mandulu
    samayam eeroju ivala repu ninna udayam madhyanam sayantram ratri somavaram mangalavaram
    budhavaram guruvaram shukravaram sanivaram aadivaram selavu nagadu appu vayida billu rasidu
    pannu chirunama phiryadu sandeham samacharam vivaralu sthithi nirdharana sahayam samadhanam ani
    """
)

# Words that may be capitalised anywhere in a line: acronyms, the brand, and weekday names.
CAPITALISED_ANYWHERE: frozenset[str] = _words(
    """
    ac ai am atm cod ct ecg emi emis gst id imps inr kyc mri neft ok pm qr rs rtgs sms
    upi whatsapp x-ray xray arohha
    monday tuesday wednesday thursday friday saturday sunday
    mondays tuesdays wednesdays thursdays fridays saturdays sundays
    """
)

ALLOWED_WORDS: frozenset[str] = (
    _ENGLISH | _HINDI_NATIVE | _HINDI_ROMAN | _TELUGU_NATIVE | _TELUGU_ROMAN | CAPITALISED_ANYWHERE
)

# A capitalised Latin word is treated as a possible proper noun unless it is one of these, at the
# start of a sentence. Each is an ordinary word that a summary sentence can open with, and none is
# a common personal name in India.
SENTENCE_STARTERS: frozenset[str] = _words(
    """
    a an the also are asked asks ask book booked booking bookings call callback caller caller's callers
    can cancel canceled cancelled charges check clinic complaint complaints confirm confirmed
    consultation consultations cost costs could customer customer's customers delivery did discount
    discounts do doctor doctor's does enquired enquiry evening fee fees follow followup friday hello
    hi home how inquired inquiry insurance is issue morning monday need needed needs new night no
    open order orders parking patient patient's patients payment payments person please problem query
    question questions refund refunds report reports request requested requests reschedule
    rescheduled saturday service services should someone sorry status sunday test tests thank thanks
    thursday timing timings today tomorrow treatment tuesday update urgent want wanted wants was
    wednesday were what when where which who why would yes yesterday
    kya kab kahan kitna kitni kitne kaise kaun kyun grahak mareez aaj
    emi emiti enti eppudu ekkada ela enduku enta entha evaru repu ninna ivala eeroju
    """
)

# Honorifics and name markers. A line containing one is about a person by name.
NAME_CUES: frozenset[str] = _words(
    """
    mr mrs ms miss mister sir sirji madam maam mam sahab saab sahib dr prof professor shri sri smt
    kumari ji garu gaaru babu bhai bhaiya didi behan uncle aunty auntie anna akka amma ayya nanna
    thambi name names named naam peru surname firstname
    श्री श्रीमती सुश्री कुमारी जी साहब साहिब भाई भैया दीदी बहन चाचा चाची मामा मामी नाम डॉ प्रोफेसर सर मैडम
    गारू गारु
    గారు గారి గారికి శ్రీ శ్రీమతి కుమారి బాబు అన్న అన్నయ్య అక్క అమ్మ అయ్యా అయ్య నాన్న సార్ మేడమ్ మేడం
    పేరు
    """
)

# A line that names an identifier and also holds any digit or number word is refused whole, even
# if the digits are few. "last four digits 2345" or "OTP 1234" must not pass the digit limits.
IDENTIFIER_CONTEXT: frozenset[str] = _words(
    """
    phone phones telephone mobile cell number numbers nambar numbar contact whatsapp ph tel otp pin
    pincode cvv cvc aadhaar aadhar adhaar adhar uid pan card cards account accounts ifsc upi passport
    voter licence license dob birthday birth expiry password passcode roll flat plot door house
    pincode zip
    फोन फ़ोन मोबाइल नंबर संपर्क व्हाट्सएप ओटीपी पिन सीवीवी आधार पैन कार्ड खाता यूपीआई पासवर्ड जन्म
    ఫోన్ మొబైల్ నంబర్ నెంబర్ నంబరు వాట్సాప్ ఓటీపీ పిన్ సీవీవీ ఆధార్ పాన్ కార్డు ఖాతా యూపీఐ పాస్వర్డ్
    పుట్టిన
    """
)

# Words that join digits read out one by one without ending the read-out.
SPELLED_DIGIT_CONNECTORS: frozenset[str] = _words("and aur और mariyu మరియు then phir फिर taruvata తర్వాత")

# Telugu attaches case endings directly to a noun. A listed noun with one of these endings counts
# as the noun, so the vocabulary need not list every inflected form. The stem must be at least four
# characters long, so that short names cannot be read as a tiny word plus an ending.
TELUGU_NATIVE_SUFFIXES: tuple[str, ...] = ("కు", "కి", "కే", "లో", "లే", "నే", "ని", "ను", "తో", "గా")
TELUGU_ROMAN_SUFFIXES: tuple[str, ...] = ("ku", "ki", "ke", "lo", "le", "ne", "ni", "nu", "tho", "ga")
SUFFIX_MIN_STEM_CHARS = 4
