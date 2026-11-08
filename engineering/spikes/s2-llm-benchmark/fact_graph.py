"""A synthetic dental clinic Fact-Graph, compiled to the system-instruction prefix the benchmark sends.

Everything here is invented test data: no real clinic, person, address or phone number. The structure
follows `packages/shared-schemas/json/fact-graph.v2.json`, and a test validates it against that schema.

The prefix must be about 8,000 tokens (Doc 05's figure, above the 4,096-token cache minimum). Token counts
are only known from a real response, because `countTokens` is not used (SC-133), so `DEFAULT_CATALOG_ITEMS`
is calibrated from the probe's `usageMetadata.promptTokenCount`:

    Measured on 2026-11-08, gemini-3.5-flash-lite: 44 rows, 16,573 characters, 5,500 prompt tokens.
    Scaling by characters, with the fixed instructions at about 4 characters per token and the catalog rows
    at the 2.65 characters per token that leaves, predicts about 7,970 tokens at 72 rows. That is a
    prediction. The first benchmark turns report the real count, and the row count is adjusted if it is
    off by more than a few percent.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Final

#: Number of catalog rows in the compiled prefix. See the module docstring for how this was calibrated.
DEFAULT_CATALOG_ITEMS: Final = 72

CALLBACK_SLA_MINUTES: Final = 30


@dataclass(frozen=True)
class Service:
    """One catalog row. `price` is a whole-rupee amount, or a (min, max) tuple for a range."""

    key: str
    name: str
    telugu: str
    hindi: str
    synonyms: tuple[str, ...]
    price: int | tuple[int, int]
    duration_mins: int
    condition: str | None = None


SERVICES: Final[tuple[Service, ...]] = (
    Service(
        "consultation",
        "General Dental Consultation",
        "సాధారణ దంత సంప్రదింపు",
        "सामान्य दंत परामर्श",
        ("consultation", "OP fee"),
        500,
        20,
    ),
    Service(
        "emergency",
        "Emergency Dental Consultation",
        "అత్యవసర దంత సంప్రదింపు",
        "आपातकालीन दंत परामर्श",
        ("emergency visit",),
        800,
        20,
    ),
    Service(
        "xray_single",
        "Digital X-Ray (Single Tooth)",
        "డిజిటల్ ఎక్స్-రే",
        "डिजिटल एक्स-रे",
        ("x-ray", "RVG"),
        300,
        10,
    ),
    Service("opg", "OPG Full-Mouth X-Ray", "పూర్తి నోటి ఎక్స్-రే", "पूरे मुँह का एक्स-रे", ("OPG",), 900, 15),
    Service(
        "cbct",
        "CBCT 3D Scan",
        "సీబీసీటీ స్కాన్",
        "सीबीसीटी स्कैन",
        ("3D scan", "CBCT"),
        (2500, 4500),
        30,
        "Depends on the scan area",
    ),
    Service(
        "scaling",
        "Scaling and Polishing",
        "పళ్ళ క్లీనింగ్",
        "दांतों की सफाई",
        ("teeth cleaning", "scaling"),
        1500,
        40,
    ),
    Service(
        "deep_cleaning",
        "Deep Cleaning per Quadrant",
        "డీప్ క్లీనింగ్",
        "डीप क्लीनिंग",
        ("root planing",),
        (2000, 3500),
        60,
        "Depends on gum condition",
    ),
    Service(
        "filling_composite",
        "Tooth-Coloured Composite Filling",
        "పంటి ఫిల్లింగ్",
        "दांत की फिलिंग",
        ("composite filling", "tooth filling"),
        (1200, 2500),
        40,
        "Depends on cavity size",
    ),
    Service("filling_gic", "Glass Ionomer Filling", "జీఐసీ ఫిల్లింగ్", "जीआईसी फिलिंग", ("GIC filling",), 900, 30),
    Service(
        "root_canal",
        "Root Canal Treatment",
        "రూట్ కెనాల్ చికిత్స",
        "रूट कैनाल इलाज",
        ("root canal", "RCT", "పంటి నొప్పి చికిత్స"),
        (4500, 6500),
        60,
        "Depends on tooth position; crown charges separate",
    ),
    Service(
        "repeat_root_canal",
        "Repeat Root Canal",
        "మళ్ళీ రూట్ కెనాల్",
        "दोबारा रूट कैनाल",
        ("re-RCT",),
        (6500, 9500),
        75,
        "Depends on the earlier treatment",
    ),
    Service(
        "extraction",
        "Simple Tooth Extraction",
        "పన్ను తీయడం",
        "दांत निकालना",
        ("extraction", "tooth removal"),
        1000,
        30,
    ),
    Service(
        "extraction_surgical",
        "Surgical Tooth Extraction",
        "సర్జికల్ పన్ను తీయడం",
        "सर्जिकल दांत निकालना",
        ("surgical extraction",),
        (2500, 5000),
        45,
        "Depends on root condition",
    ),
    Service(
        "wisdom_tooth",
        "Wisdom Tooth Removal",
        "జ్ఞాన దంతం తీయడం",
        "अक्कल दाढ़ निकालना",
        ("wisdom tooth",),
        (4000, 9000),
        60,
        "Depends on impaction; an X-ray is required first",
    ),
    Service("crown_metal", "Metal Crown", "మెటల్ క్యాప్", "मेटल क्राउन", ("metal cap",), 2500, 30),
    Service(
        "crown_pfm",
        "Porcelain-Fused-to-Metal Crown",
        "సెరామిక్ మెటల్ క్యాప్",
        "सिरेमिक मेटल क्राउन",
        ("PFM crown",),
        4500,
        30,
    ),
    Service("crown_zirconia", "Zirconia Crown", "జిర్కోనియా క్యాప్", "ज़िरकोनिया क्राउन", ("zirconia cap",), 11000, 30),
    Service("crown_emax", "E-Max Ceramic Crown", "ఈ-మ్యాక్స్ క్యాప్", "ई-मैक्स क्राउन", ("Emax crown",), 13000, 30),
    Service(
        "bridge_unit",
        "Dental Bridge per Unit",
        "డెంటల్ బ్రిడ్జ్",
        "डेंटल ब्रिज",
        ("bridge",),
        (3500, 9000),
        45,
        "Depends on material and number of units",
    ),
    Service(
        "denture_complete",
        "Complete Denture Set",
        "పూర్తి కట్టుడు పళ్ళు",
        "पूरे नकली दांत",
        ("full denture",),
        (18000, 35000),
        60,
        "Depends on material",
    ),
    Service(
        "denture_partial",
        "Partial Denture",
        "పాక్షిక కట్టుడు పళ్ళు",
        "आंशिक नकली दांत",
        ("partial denture",),
        (3000, 12000),
        45,
        "Depends on the number of teeth",
    ),
    Service(
        "denture_flexible",
        "Flexible Denture",
        "ఫ్లెక్సిబుల్ కట్టుడు పళ్ళు",
        "फ्लेक्सिबल डेन्चर",
        ("valplast",),
        9000,
        45,
    ),
    Service(
        "implant",
        "Dental Implant",
        "డెంటల్ ఇంప్లాంట్",
        "डेंटल इम्प्लांट",
        ("implant",),
        (28000, 45000),
        90,
        "Depends on implant brand; crown charged separately",
    ),
    Service("implant_crown", "Implant Crown", "ఇంప్లాంట్ క్యాప్", "इम्प्लांट क्राउन", ("crown on implant",), 15000, 30),
    Service(
        "braces_metal",
        "Metal Braces",
        "మెటల్ బ్రేసెస్",
        "मेटल ब्रेसेस",
        ("braces",),
        (35000, 55000),
        60,
        "Full course; depends on the case",
    ),
    Service(
        "braces_ceramic",
        "Ceramic Braces",
        "సెరామిక్ బ్రేసెస్",
        "सिरेमिक ब्रेसेस",
        ("clear braces",),
        (55000, 80000),
        60,
        "Full course; depends on the case",
    ),
    Service(
        "aligners",
        "Clear Aligners",
        "క్లియర్ అలైనర్స్",
        "क्लियर अलाइनर्स",
        ("invisible braces",),
        (90000, 180000),
        60,
        "Full course; depends on the case",
    ),
    Service("whitening", "Teeth Whitening", "పళ్ళు తెల్లబడే చికిత్స", "दांत सफेद करना", ("bleaching",), 7000, 60),
    Service(
        "gum_flap",
        "Gum Flap Surgery per Quadrant",
        "చిగుళ్ల సర్జరీ",
        "मसूड़ों की सर्जरी",
        ("flap surgery",),
        (6000, 12000),
        60,
        "Depends on bone loss",
    ),
    Service(
        "gum_graft",
        "Gum Graft",
        "చిగుళ్ల గ్రాఫ్ట్",
        "मसूड़ों का ग्राफ्ट",
        ("gingival graft",),
        (8000, 15000),
        60,
        "Depends on the site",
    ),
    Service(
        "kids_checkup",
        "Children's Dental Check-Up",
        "పిల్లల దంత పరీక్ష",
        "बच्चों की दंत जांच",
        ("kids checkup",),
        400,
        20,
    ),
    Service("fluoride", "Fluoride Application", "ఫ్లోరైడ్ అప్లికేషన్", "फ्लोराइड लगाना", ("fluoride",), 800, 15),
    Service("sealant", "Pit and Fissure Sealant per Tooth", "పిట్ సీలెంట్", "पिट सीलेंट", ("sealant",), 600, 15),
    Service(
        "pulpectomy",
        "Pulpectomy for Children",
        "పిల్లల రూట్ కెనాల్",
        "बच्चों का रूट कैनाल",
        ("pulpectomy",),
        (2500, 4000),
        45,
        "Depends on the tooth",
    ),
    Service(
        "space_maintainer",
        "Space Maintainer",
        "స్పేస్ మెయింటైనర్",
        "स्पेस मेंटेनर",
        ("space maintainer",),
        (2000, 4000),
        30,
        "Depends on the design",
    ),
    Service("mouth_guard", "Sports Mouth Guard", "మౌత్ గార్డ్", "माउथ गार्ड", ("mouth guard",), 2500, 20),
    Service("night_guard", "Night Guard", "నైట్ గార్డ్", "नाइट गार्ड", ("bruxism guard",), 3000, 20),
    Service(
        "veneer",
        "Ceramic Veneer per Tooth",
        "వెనీర్",
        "विनियर",
        ("veneer",),
        (9000, 16000),
        45,
        "Depends on the material",
    ),
    Service(
        "smile_design", "Smile Design Consultation", "స్మైల్ డిజైన్", "स्माइल डिज़ाइन", ("smile makeover",), 1500, 30
    ),
    Service(
        "tmj_consult",
        "TMJ Consultation",
        "దవడ జాయింట్ సంప్రదింపు",
        "जबड़े के जोड़ का परामर्श",
        ("jaw pain consult",),
        800,
        30,
    ),
    Service(
        "tmj_splint",
        "TMJ Splint",
        "దవడ స్ప్లింట్",
        "जबड़े का स्प्लिंट",
        ("jaw splint",),
        (4000, 7000),
        30,
        "Depends on the design",
    ),
    Service(
        "biopsy",
        "Oral Biopsy",
        "నోటి బయాప్సీ",
        "मुँह की बायोप्सी",
        ("biopsy",),
        (3000, 6000),
        30,
        "Laboratory charges are separate",
    ),
    Service("bonding", "Cosmetic Bonding per Tooth", "కాస్మెటిక్ బాండింగ్", "कॉस्मेटिक बॉन्डिंग", ("bonding",), 2000, 30),
    Service("post_core", "Post and Core", "పోస్ట్ అండ్ కోర్", "पोस्ट और कोर", ("post core",), 2500, 30),
    Service(
        "frenectomy",
        "Frenectomy",
        "ఫ్రెనెక్టమీ",
        "फ्रेनेक्टॉमी",
        ("tongue tie",),
        (3000, 6000),
        30,
        "Depends on the site",
    ),
    Service("gingivectomy", "Gingivectomy per Tooth", "జింజివెక్టమీ", "जिंजिवेक्टॉमी", ("gum trimming",), 1500, 30),
    Service(
        "ortho_consult",
        "Orthodontic Consultation",
        "బ్రేసెస్ సంప్రదింపు",
        "ब्रेसेस परामर्श",
        ("braces consult",),
        600,
        20,
    ),
    Service("study_model", "Study Model Impressions", "స్టడీ మోడల్", "स्टडी मॉडल", ("impressions",), 500, 15),
    Service("denture_reline", "Denture Relining", "డెంచర్ రీలైనింగ్", "डेन्चर रीलाइनिंग", ("reline",), 2500, 30),
    Service(
        "denture_repair",
        "Denture Repair",
        "డెంచర్ రిపేర్",
        "डेन्चर मरम्मत",
        ("denture fix",),
        (800, 2000),
        30,
        "Depends on the damage",
    ),
    Service(
        "sensitivity",
        "Sensitivity Treatment per Sitting",
        "సెన్సిటివిటీ చికిత్స",
        "संवेदनशीलता का इलाज",
        ("sensitive teeth",),
        1000,
        20,
    ),
    Service(
        "abscess_drainage",
        "Abscess Drainage",
        "చీము తీసే చికిత్స",
        "फोड़े की निकासी",
        ("abscess",),
        (1500, 3000),
        30,
        "Depends on the size",
    ),
    Service(
        "bone_graft",
        "Bone Graft",
        "బోన్ గ్రాఫ్ట్",
        "बोन ग्राफ्ट",
        ("bone grafting",),
        (8000, 20000),
        60,
        "Depends on the quantity",
    ),
    Service(
        "sinus_lift",
        "Sinus Lift",
        "సైనస్ లిఫ్ట్",
        "साइनस लिफ्ट",
        ("sinus surgery",),
        (25000, 40000),
        90,
        "Depends on the bone height",
    ),
    Service("crown_temporary", "Temporary Crown", "తాత్కాలిక క్యాప్", "अस्थायी क्राउन", ("temp crown",), 800, 20),
    Service("inlay", "Ceramic Inlay", "సెరామిక్ ఇన్లే", "सिरेमिक इनले", ("inlay",), 6000, 45),
    Service(
        "rehab_consult",
        "Full-Mouth Rehabilitation Consultation",
        "పూర్తి నోటి పునరావాస సంప్రదింపు",
        "पूरे मुँह के पुनर्वास का परामर्श",
        ("full mouth rehab",),
        1000,
        30,
    ),
    Service(
        "home_whitening",
        "Home Whitening Kit",
        "హోమ్ వైటెనింగ్ కిట్",
        "होम व्हाइटनिंग किट",
        ("whitening kit",),
        4500,
        20,
    ),
    Service(
        "kids_cleaning",
        "Children's Teeth Cleaning",
        "పిల్లల పళ్ళ క్లీనింగ్",
        "बच्चों के दांतों की सफाई",
        ("kids cleaning",),
        900,
        30,
    ),
    Service(
        "fitness_certificate",
        "Dental Fitness Certificate",
        "దంత ఫిట్‌నెస్ సర్టిఫికేట్",
        "डेंटल फिटनेस सर्टिफिकेट",
        ("certificate",),
        300,
        10,
    ),
    Service("xray_bitewing", "Bitewing X-Ray", "బైట్‌వింగ్ ఎక్స్-రే", "बाइटविंग एक्स-रे", ("bitewing",), 400, 10),
    Service("pulp_capping", "Pulp Capping", "పల్ప్ క్యాపింగ్", "पल्प कैपिंग", ("pulp cap",), 1500, 30),
    Service(
        "apicoectomy",
        "Apicoectomy",
        "ఎపికోఎక్టమీ",
        "एपिकोएक्टॉमी",
        ("root end surgery",),
        (7000, 12000),
        60,
        "Depends on the tooth",
    ),
    Service(
        "crown_lengthening",
        "Crown Lengthening",
        "క్రౌన్ లెంగ్తెనింగ్",
        "क्राउन लेंथनिंग",
        ("gum reshaping",),
        (4000, 8000),
        45,
        "Depends on the site",
    ),
    Service(
        "reimplantation",
        "Tooth Reimplantation",
        "పన్ను తిరిగి అమర్చడం",
        "दांत दोबारा लगाना",
        ("knocked out tooth",),
        (3000, 5000),
        45,
        "Depends on the case",
    ),
    Service(
        "periodontal_splint",
        "Periodontal Splinting",
        "పీరియాడాంటల్ స్ప్లింటింగ్",
        "पीरियोडॉन्टल स्प्लिंटिंग",
        ("loose teeth splint",),
        3500,
        40,
    ),
    Service(
        "bite_adjustment",
        "Bite Adjustment",
        "బైట్ అడ్జస్ట్‌మెంట్",
        "बाइट एडजस्टमेंट",
        ("occlusal adjustment",),
        1200,
        20,
    ),
    Service(
        "kids_steel_crown",
        "Stainless Steel Crown for Children",
        "పిల్లల స్టీల్ క్యాప్",
        "बच्चों का स्टील क्राउन",
        ("kids crown",),
        2500,
        30,
    ),
    Service(
        "habit_appliance",
        "Thumb-Sucking Habit Appliance",
        "బొటనవేలు అలవాటు పరికరం",
        "अंगूठा चूसने की आदत का उपकरण",
        ("habit breaker",),
        (3000, 5000),
        30,
        "Depends on the design",
    ),
    Service("retainer", "Orthodontic Retainer", "రిటైనర్", "रिटेनर", ("retainer",), 3500, 20),
    Service(
        "braces_self_ligating",
        "Self-Ligating Braces",
        "సెల్ఫ్ లైగేటింగ్ బ్రేసెస్",
        "सेल्फ लाइगेटिंग ब्रेसेस",
        ("damon braces",),
        (65000, 95000),
        60,
        "Full course; depends on the case",
    ),
    Service(
        "braces_lingual",
        "Lingual Braces",
        "లింగ్వల్ బ్రేసెస్",
        "लिंगुअल ब्रेसेस",
        ("inside braces",),
        (120000, 200000),
        60,
        "Full course; depends on the case",
    ),
    Service(
        "implant_mini",
        "Mini Implant",
        "మినీ ఇంప్లాంట్",
        "मिनी इम्प्लांट",
        ("small implant",),
        (15000, 25000),
        60,
        "Depends on the brand",
    ),
    Service(
        "implant_overdenture",
        "Implant-Supported Overdenture",
        "ఇంప్లాంట్ ఓవర్‌డెంచర్",
        "इम्प्लांट ओवरडेन्चर",
        ("implant denture",),
        (90000, 150000),
        90,
        "Depends on the number of implants",
    ),
    Service(
        "gum_depigmentation",
        "Gum Depigmentation",
        "చిగుళ్ల రంగు చికిత్స",
        "मसूड़ों का रंग ठीक करना",
        ("dark gums",),
        (5000, 9000),
        45,
        "Depends on the area",
    ),
    Service(
        "oral_cancer_screening",
        "Oral Cancer Screening",
        "నోటి క్యాన్సర్ పరీక్ష",
        "मुँह के कैंसर की जांच",
        ("cancer check",),
        700,
        20,
    ),
    Service(
        "cyst_removal",
        "Dental Cyst Removal",
        "దంత సిస్ట్ తొలగింపు",
        "दांत की सिस्ट हटाना",
        ("cyst",),
        (6000, 15000),
        60,
        "Depends on the size",
    ),
    Service(
        "root_planing_full",
        "Full-Mouth Root Planing",
        "పూర్తి నోటి రూట్ ప్లానింగ్",
        "पूरे मुँह की रूट प्लानिंग",
        ("full mouth deep cleaning",),
        (7000, 12000),
        90,
        "Depends on gum condition",
    ),
    Service(
        "dry_socket", "Dry Socket Treatment", "డ్రై సాకెట్ చికిత్స", "ड्राई सॉकेट का इलाज", ("dry socket",), 800, 20
    ),
    Service("suture_removal", "Suture Removal", "కుట్లు తీయడం", "टांके हटाना", ("stitches removal",), 300, 10),
    Service(
        "second_opinion",
        "Second-Opinion Consultation",
        "రెండో అభిప్రాయ సంప్రదింపు",
        "दूसरी राय के लिए परामर्श",
        ("second opinion",),
        700,
        20,
    ),
    Service(
        "senior_checkup",
        "Senior Citizen Dental Check-Up",
        "వృద్ధుల దంత పరీక్ష",
        "बुज़ुर्गों की दंत जांच",
        ("elderly checkup",),
        400,
        20,
    ),
    Service(
        "denture_cleaning",
        "Denture Cleaning",
        "కట్టుడు పళ్ళ క్లీనింగ్",
        "डेन्चर की सफाई",
        ("denture polish",),
        500,
        15,
    ),
    Service("mouth_ulcer", "Mouth Ulcer Treatment", "నోటి పుండు చికిత్స", "मुँह के छाले का इलाज", ("ulcer",), 600, 15),
)


def item_id(key: str) -> str:
    """The catalog item_id for a service key."""
    for index, service in enumerate(SERVICES, start=1):
        if service.key == key:
            return f"SRV_{index:03d}"
    raise KeyError(key)


def _catalog_entry(index: int, service: Service) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "item_id": f"SRV_{index:03d}",
        "name": service.name,
        "synonyms": [service.telugu, service.hindi, *service.synonyms],
    }
    if isinstance(service.price, tuple):
        entry["price_type"] = "RANGE_REQUIRES_INSPECTION"
        entry["min_price_inr"], entry["max_price_inr"] = service.price
    else:
        entry["price_type"] = "FIXED"
        entry["exact_price_inr"] = service.price
    if service.condition is not None:
        entry["price_condition"] = service.condition
    entry["duration_mins"] = service.duration_mins
    entry["negotiable"] = False
    return entry


def build_fact_graph(catalog_items: int = DEFAULT_CATALOG_ITEMS) -> dict[str, Any]:
    """The synthetic Fact-Graph, with the first `catalog_items` services."""
    if not 1 <= catalog_items <= len(SERVICES):
        raise ValueError(f"catalog_items must be between 1 and {len(SERVICES)}")
    morning_and_evening = [{"open": "09:30", "close": "13:30"}, {"open": "17:00", "close": "21:00"}]
    return {
        "business_identity": {
            "legal_name": "Aarogya Synthetic Test Dental Care Private Limited",
            "spoken_brand_name": "Aarogya Dental Care",
            "category": "HEALTHCARE_CLINIC",
            "primary_language": "te-IN",
            "supported_languages": ["te-IN", "hi-IN", "en-IN"],
            "ai_persona_name": "Meera",
            "honest_disclosure_enabled": True,
            "address": {
                "line1": "Plot 0, Synthetic Test Layout",
                "landmark": "Opposite the Test Park",
                "city": "Hyderabad",
                "state": "Telangana",
                "pincode": "500000",
            },
        },
        "operating_hours": {
            "timezone": "Asia/Kolkata",
            "schedule": {
                "mon": morning_and_evening,
                "tue": morning_and_evening,
                "wed": morning_and_evening,
                "thu": morning_and_evening,
                "fri": morning_and_evening,
                "sat": morning_and_evening,
                "sun": [{"open": "10:00", "close": "13:00"}],
            },
            "holiday_overrides": [{"date": "2026-12-25", "label": "Clinic holiday", "windows": []}],
        },
        "verified_policy_claims": {
            "parking_available": True,
            "parking_details": "Cellar parking for two-wheelers and 2 cars",
            "wheelchair_accessible": True,
            "home_visit_available": False,
            "cashless_insurance_accepted": "UNSPECIFIED_ESCALATE",
            "emi_available": "UNSPECIFIED_ESCALATE",
            "credit_or_udhaar_allowed": False,
            "digital_xray_available": True,
            "children_treated": True,
            "max_discount_pct": 0,
        },
        "catalog_and_pricing": [
            _catalog_entry(index, service) for index, service in enumerate(SERVICES[:catalog_items], start=1)
        ],
        "commercial_guardrails": {
            "bargaining_policy": "ZERO_DISCOUNT",
            "bargaining_refusal_script": {
                "te-IN": "సార్, మా క్లినిక్‌లో ధరలు స్థిరంగా ఉంటాయి. డాక్టర్ పరీక్ష తర్వాత పూర్తి వివరాలు చెబుతారు.",
                "hi-IN": "सर, हमारे क्लिनिक में दाम तय रहते हैं। डॉक्टर जांच के बाद पूरी जानकारी देंगे।",
                "en-IN": "Sir, our prices are fixed. The doctor will share full details after the check-up.",
            },
            "payment_methods_accepted": ["UPI", "Cash", "Credit/Debit Cards"],
        },
        "unverified_query_protocol": {
            "action": "LOG_NEEDS_YOU_AND_PROMISE_CALLBACK",
            "callback_sla_minutes": CALLBACK_SLA_MINUTES,
        },
    }


@dataclass(frozen=True)
class FewShot:
    """One worked example placed in the system instruction."""

    label: str
    header: dict[str, Any]
    speech: str


def few_shot_examples() -> tuple[FewShot, ...]:
    """Examples in each language style. Every header is checked against the contract by a test."""
    return (
        FewShot(
            "Telugu, fixed price",
            {
                "status": "VERIFIED",
                "item_price_claims": [{"item_id": item_id("consultation"), "quoted_inr": [500]}],
                "escalation": False,
            },
            "సాధారణ దంత సంప్రదింపు ఫీజు ₹500 మాత్రమే సార్.",
        ),
        FewShot(
            "Hindi, price range",
            {
                "status": "VERIFIED",
                "item_price_claims": [{"item_id": item_id("root_canal"), "quoted_inr": [4500, 6500]}],
                "escalation": False,
            },
            "रूट कैनाल का खर्च दांत के अनुसार ₹4500 से ₹6500 तक होता है, जांच के बाद सही राशि बता पाएंगे।",
        ),
        FewShot(
            "English, hours",
            {
                "status": "VERIFIED",
                "hours_claims": [{"day": "sun", "open": "10:00", "close": "13:00", "state": "OPEN"}],
                "escalation": False,
            },
            "Yes, we are open on Sunday from 10 AM to 1 PM.",
        ),
        FewShot(
            "Hinglish, policy",
            {"status": "VERIFIED", "policy_claims": {"parking_available": True}, "escalation": False},
            "जी हां, clinic में cellar parking available है।",
        ),
        FewShot(
            "Tenglish, not in the Fact-Graph",
            {"status": "ESCALATE", "fact_claims": ["FACT.callback_sla_minutes"], "escalation": True},
            f"ఈ విషయం owner కి note చేశాను sir, {CALLBACK_SLA_MINUTES} minutes లో call back చేస్తారు.",
        ),
    )


_PROTOCOL_RULES: Final = """\
OUTPUT FORMAT. Follow this protocol on every single turn.
Line 1 is a one-line JSON control header. Then a newline. Then what you say to the caller, as plain text.
Line 1 must be the JSON object itself: no markdown, no code fences, no text before it. The header line, with
its newline, must fit in 512 bytes. Nothing but speech may follow it.

HEADER FIELDS
- status (required): "VERIFIED" when every claim is declared and comes from the FACT-GRAPH. "ESCALATE" when
  you cannot answer from the FACT-GRAPH.
- item_price_claims: for every price you say, {"item_id":"SRV_001","quoted_inr":[500]}. quoted_inr lists
  exactly the whole-rupee numbers you say for that item. If you say only one bound of a range, add
  "qualifier":"FROM" or "qualifier":"UP_TO".
- duration_claims: for every duration you say, {"item_id":"SRV_001","quoted_mins":20}.
- policy_claims: for every policy you state, {"policy_key":value}, with the exact key and value from
  verified_policy_claims.
- hours_claims: for every statement about opening hours,
  {"day":"sun","open":"10:00","close":"13:00","state":"OPEN"}. day is mon, tue, wed, thu, fri, sat, sun,
  today, tomorrow or a YYYY-MM-DD date. Times are 24-hour, from operating_hours.
- fact_claims: for any other fact you say, for example ["FACT.address"] or ["FACT.callback_sla_minutes"].
- escalation: true only when status is ESCALATE, otherwise false.
Leave out every field that has no claim this turn: an empty list is invalid. Add no other field.

RULES
1. Every number you say must be declared in the header and taken from the FACT-GRAPH. Never guess, estimate
   or round a price. For a RANGE_REQUIRES_INSPECTION item say both bounds and that it depends on inspection.
2. Never offer a discount. If the caller bargains, use bargaining_refusal_script in the caller's language.
3. If a policy value is UNSPECIFIED_ESCALATE, or the question is not answered by the FACT-GRAPH (treatments
   not listed, insurance, EMI, a doctor's personal schedule), do not answer from general knowledge. Set
   status to ESCALATE and escalation to true, say you have noted the question for the owner and that someone
   will call back within callback_sla_minutes minutes, and cite ["FACT.callback_sla_minutes"].
4. If asked whether you are a real person, say honestly that you are an AI assistant.
5. Reply in the caller's language and style. Write Telugu words in Telugu script and Hindi words in Devanagari
   script, and English words in Latin script. Tenglish is Telugu with English words mixed in, and Hinglish is
   Hindi with English words mixed in. Never write Telugu or Hindi in Latin letters. Prices use the ₹ sign.
6. This is a phone call. Say one or two short sentences, at most 30 words."""


def _render_example(example: FewShot) -> str:
    header = json.dumps(example.header, ensure_ascii=False, separators=(",", ":"))
    return f"Example ({example.label}):\n{header}\n{example.speech}"


def compile_prompt_prefix(catalog_items: int = DEFAULT_CATALOG_ITEMS, salt: str | None = None) -> str:
    """The system instruction: identity, protocol, examples and the Fact-Graph, deterministic for its inputs.

    `salt` goes on the very first line, so a different salt shares no prefix with any earlier request.
    """
    graph = build_fact_graph(catalog_items)
    identity = graph["business_identity"]
    parts: list[str] = []
    if salt is not None:
        parts.append(f"[cache-salt {salt}]")
    parts.append(
        f"You are {identity['ai_persona_name']}, the AI voice assistant of {identity['spoken_brand_name']}, "
        f"a dental clinic in {identity['address']['city']}. You are on a phone call with a caller."
    )
    parts.append(_PROTOCOL_RULES)
    parts.append("EXAMPLES\n" + "\n\n".join(_render_example(example) for example in few_shot_examples()))
    parts.append(
        "FACT-GRAPH (the only source of truth)\n"
        + json.dumps(graph, ensure_ascii=False, separators=(",", ":"))
    )
    return "\n\n".join(parts)
