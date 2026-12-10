"""The 80 ESG indicators grouped by theme, with a short name a reader recognises.

One source for two readers: the site's "What you can ask about" section and the
server's answer to "which indicators do you have?". The World Bank's own topic
tags are too coarse and too many per indicator (forest area is "Agriculture",
"Climate Change" and "Environment" at once) to show a person, so the grouping
is ours. A unit test keeps it equal to the catalogue's ESG list.
"""

THEMES: dict[str, dict[str, str]] = {
    "Emissions and climate": {
        "EN.GHG.ALL.MT.CE.AR5": "Total greenhouse gas emissions",
        "EN.GHG.ALL.PC.CE.AR5": "Greenhouse gas emissions per person",
        "EN.GHG.CO2.MT.CE.AR5": "CO2 emissions",
        "EN.GHG.CH4.MT.CE.AR5": "Methane emissions",
        "EN.GHG.N2O.MT.CE.AR5": "Nitrous oxide emissions",
        "EN.GHG.CO2.LU.MT.CE.AR5": "CO2 from land use and forestry",
        "EN.CLC.HEAT.XD": "Extreme heat days (heat index 35)",
        "EN.CLC.CDDY.XD": "Cooling degree days",
        "EN.CLC.HDDY.XD": "Heating degree days",
        "EN.CLC.SPEI.XD": "Drought index (SPEI)",
        "EN.LND.LTMP.DC": "Land surface temperature",
        "EN.CLC.CSTP.ZS": "Coastal protection",
    },
    "Energy": {
        "EG.ELC.ACCS.ZS": "Access to electricity",
        "EG.ELC.ACCS.RU.ZS": "Access to electricity in rural areas",
        "EG.CFT.ACCS.ZS": "Access to clean cooking fuels",
        "EG.ELC.RNEW.ZS": "Renewable share of electricity",
        "EG.FEC.RNEW.ZS": "Renewable share of energy consumption",
        "EG.ELC.COAL.ZS": "Coal share of electricity",
        "EG.USE.COMM.FO.ZS": "Fossil fuel share of energy use",
        "EG.USE.PCAP.KG.OE": "Energy use per person",
        "EG.EGY.PRIM.PP.KD": "Energy intensity of the economy",
        "EG.IMP.CONS.ZS": "Net energy imports",
    },
    "Land, water and nature": {
        "AG.LND.FRST.ZS": "Forest area",
        "AG.LND.FRLS.HA": "Tree cover loss",
        "AG.LND.PFLS.HA": "Primary forest loss",
        "AG.LND.AGRI.ZS": "Agricultural land",
        "ER.PTD.TOTL.ZS": "Protected areas",
        "EN.MAM.THRD.NO": "Threatened mammal species",
        "ER.H2O.FWST.ZS": "Water stress",
        "ER.H2O.FWTL.ZS": "Freshwater withdrawals",
        "EN.H2O.BDYS.ZS": "Water bodies with good water quality",
        "EN.ATM.PM25.MC.M3": "PM2.5 air pollution",
        "NY.ADJ.DFOR.GN.ZS": "Net forest depletion (% of GNI)",
        "NY.ADJ.DRES.GN.ZS": "Natural resource depletion (% of GNI)",
        "AG.PRD.FOOD.XD": "Food production index",
        "NV.AGR.TOTL.ZS": "Agriculture, forestry and fishing (% of GDP)",
    },
    "Health": {
        "SP.DYN.LE00.IN": "Life expectancy",
        "SH.DYN.MORT": "Under-5 mortality",
        "SH.MED.BEDS.ZS": "Hospital beds",
        "SH.H2O.SMDW.ZS": "Safely managed drinking water",
        "SH.STA.SMSS.ZS": "Safely managed sanitation",
        "SN.ITK.DEFC.ZS": "Undernourishment",
        "SH.STA.OWAD.ZS": "Overweight adults",
        "SH.DTH.COMM.ZS": "Deaths from communicable diseases",
        "SP.UWT.TFRT": "Unmet need for contraception",
        "SP.DYN.TFRT.IN": "Fertility rate",
    },
    "Education": {
        "SE.ADT.LITR.ZS": "Adult literacy",
        "SE.PRM.CMPT.ZS": "Primary school completion",
        "SE.PRM.ENRR": "Primary school enrolment",
        "SE.ENR.PRSC.FM.ZS": "Gender parity in school enrolment",
        "SE.XPD.TOTL.GB.ZS": "Government spending on education",
    },
    "Poverty and inequality": {
        "SI.POV.DDAY": "Poverty at $3.00 a day",
        "SI.POV.UMIC": "Poverty at $8.30 a day",
        "SI.POV.NAHC": "Poverty at national poverty lines",
        "SI.POV.GINI": "Gini index",
        "SI.DST.FRST.20": "Income share of the poorest 20%",
        "SI.SPR.PGAP": "Prosperity gap",
    },
    "Work": {
        "SL.UEM.TOTL.ZS": "Unemployment",
        "SL.TLF.ACTI.ZS": "Labour force participation",
        "SL.TLF.CACT.FM.ZS": "Female-to-male labour participation",
        "SL.EMP.WORK.ZS": "Wage and salaried workers",
        "SL.EMP.WORK.FE.ZS": "Wage and salaried workers, women",
        "SL.UEM.NEET.ME.ZS": "Youth not in education, employment or training",
        "SL.UEM.NEET.FE.ME.ZS": "Young women not in education, employment or training",
        "SL.TLF.0714.ZS": "Children in employment",
    },
    "Population": {
        "EN.POP.DNST": "Population density",
        "SP.POP.65UP.TO.ZS": "Population aged 65 and over",
        "SM.POP.NETM": "Net migration",
    },
    "Governance and rights": {
        "GOV_WGI_CC.EST": "Control of corruption",
        "GOV_WGI_GE.EST": "Government effectiveness",
        "GOV_WGI_PV.EST": "Political stability",
        "GOV_WGI_RL.EST": "Rule of law",
        "GOV_WGI_RQ.EST": "Regulatory quality",
        "GOV_WGI_VA.EST": "Voice and accountability",
        "SG.GEN.PARL.ZS": "Women in parliament",
        "SD.ESR.PERF.XQ": "Economic and social rights score",
    },
    "Innovation and connectivity": {
        "IT.NET.USER.ZS": "Internet users",
        "GB.XPD.RSDV.GD.ZS": "Research and development spending",
        "IP.JRN.ARTC.SC": "Scientific journal articles",
        "IP.PAT.RESD": "Patent applications by residents",
    },
}


def as_text() -> str:
    """The catalogue by theme, one line per theme, for a tool result."""
    return "\n".join(f"{tema}: {', '.join(nomes.values())}." for tema, nomes in THEMES.items())


# Stable ids for the themes: the clarification's option values and the i18n
# keys of their labels (`theme_<id>`). The display names above can be reworded
# without breaking a parked clarification.
THEME_IDS: dict[str, str] = {
    "Emissions and climate": "emissions",
    "Energy": "energy",
    "Land, water and nature": "nature",
    "Health": "health",
    "Education": "education",
    "Poverty and inequality": "poverty",
    "Work": "work",
    "Population": "population",
    "Governance and rights": "governance",
    "Innovation and connectivity": "innovation",
}


def theme_by_id(theme_id: str) -> str | None:
    return next((tema for tema, ident in THEME_IDS.items() if ident == theme_id), None)


def theme_listing(theme: str) -> dict:
    """What `list_catalog_indicators` returns for one theme."""
    nomes = THEMES[theme]
    return {
        "theme": theme,
        "indicators": [{"code": code, "name": name} for code, name in nomes.items()],
        "message": (
            f"These are the {len(nomes)} indicators this system has on {theme}. List them "
            "for the user by name, in their language, and invite them to ask for one of "
            "them with a country. Do not fetch any data for this question."
        ),
    }
