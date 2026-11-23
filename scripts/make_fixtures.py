"""Fixtures built from real Snowflake pulls on 2026-11-11 so the UI and tests
run without a warehouse connection. Regenerate with sql/*.sql against Snowflake."""
import json
from pathlib import Path

FIX = Path(__file__).resolve().parent.parent / "data" / "fixtures"
FIX.mkdir(parents=True, exist_ok=True)

# --- gaps: V_TRACKER_AD_GAPS, non-historical, AdventHealth excluded (60 rows) -----
G = """Adventist Health|CCN South|Neurology|SOCIAL|RedditStatic_AHW_CCN_CCNS_NA_Neurology_LeadingNeurosurgeons_NA_LearnMore_NA_ENG|2026-08-04|2026-10-31|Ended|Data Ended|DELIVERING_AFTER_END|2026-08-04|2026-11-11|135074|2448
Adventist Health|CCN Network Wide|Primary Care|DISPLAY|RMED_AHW_CCN_CCN_NA_PrimaryCare_WholePersonCare_320x50_LearnMore_NA_ENG|2026-06-01|2026-10-31|Ended|Data Flowing|DELIVERING_AFTER_END|2026-06-01|2026-11-05|5150123|43928
Adventist Health|CCN Network Wide|Primary Care|DISPLAY|RMED_AHW_CCN_CCN_NA_PrimaryCare_ExpertPrimaryCare_320x50_LearnMore_NA_ENG|2026-05-01|2026-10-31|Ended|Data Flowing|DELIVERING_AFTER_END|2026-05-01|2026-11-05|7325253|62480
Adventist Health|CCN South|Spine|SOCIAL|RedditStatic_AHW_CCN_CCNS_NA_Orthopedics_SpineSurgeons_NA_LearnMore_NA_ENG|2026-08-04|2026-10-31|Ended|Data Ended|DELIVERING_AFTER_END|2026-08-10|2026-11-11|66359|1170
Adventist Health|CCN South|Spine|SOCIAL|RedditStatic_AHW_CCN_CCNS_NA_Orthopedics_SpineCare_NA_HRA_NA_ENG|2026-08-04|2026-10-31|Ended|Data Ended|DELIVERING_AFTER_END|2026-08-10|2026-11-11|56403|1024
Adventist Health|Sonora|Brand|SOCIAL|FBAnimated_AHW_GSN_AHSR_NA_Brand_InspireHealth_15_LearnMore_NA_ENG|2026-08-03|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|2026-08-03|2026-10-31|82803|392
Adventist Health|Sonora|Brand|SOCIAL|FBStatic_AHW_GSN_AHSR_NA_Brand_LongerWalks_NA_LearnMore_NA_ENG|2026-08-03|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|2026-08-03|2026-10-31|1446036|6198
Adventist Health|Sonora|Brand|SOCIAL|FBStatic_AHW_GSN_AHSR_NA_Brand_CountOnUs_NA_NA_NA_ENG|2026-08-03|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|2026-08-03|2026-10-31|145098|601
Adventist Health|Sonora|Brand|SOCIAL|FBVid_AHW_GSN_AHSR_NA_Brand_Brand_15_LearnMore_NA_ENG|2026-08-03|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|2026-08-03|2026-10-31|301494|1451
Adventist Health|CCN Network Wide|Brand|VIDEO|PVid_AHW_CCN_CCNW_NA_Brand_Brand15_NA_NA_NA_ENG|2026-08-01|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Adventist Health|Sonora|Brand|SOCIAL|FBVid_AHW_GSN_AHSR_NA_Brand_CountOnUs_NA_NA_NA_ENG|2026-08-03|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|2026-08-03|2026-10-31|112691|532
Adventist Health|OSN|Cardiology|DISPLAY|Display_AHW_OSN_Port_NA_Cardiology_UniqueHeartHealth_970x250_TakeAssessment_NA_ENG|2026-10-09|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Adventist Health|OSN|Cardiology|DISPLAY|Display_AHW_OSN_Port_NA_Cardiology_UniqueHeartHealth_300x250_TakeAssessment_NA_ENG|2026-10-09|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Adventist Health|Portland|Cardiology|DISPLAY|Display_AHW_OSN_Port_NA_Cardiology_UniqueHeartHealth_728x90_TakeAssessment_NA_ENG|2026-10-09|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Adventist Health|OSN|Cardiology|DISPLAY|Display_AHW_OSN_Port_NA_Cardiology_UniqueHeartHealth_320x50_TakeAssessment_NA_ENG|2026-10-09|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Adventist Health|Glendale|Neuro Surgery|SOCIAL|RedditStatic_AHW_SCN_AHGL_NA_Neurology_LeadingNeurosurgeons_NA_NA_NA_ENG|2026-06-15|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|2026-06-16|2026-10-22|124636|2321
Adventist Health|Rideout|OB|AUDIO|Audio_AHW_GSN_AHRO_NA_OB_AlltheFeelings_30_LearnMore_NA_ENG|2026-09-21|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Adventist Health|St. Helena|Orthopedic|SOCIAL|FBVid_AHW_NCN_AHSH_NA_Orthopedics_MovingAgain_15_LearnMore_NA_ENG|2026-11-02|2026-12-31|Live||SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Cottage Health|Peds|Pediatrics|SOCIAL|NextDoor_COT_CA_SB_NA_Pediatrics_FacePainting_NA_NA_NA_ENG|2026-06-22|2026-09-30|Ended|Data Ended|DELIVERING_AFTER_END|2026-06-23|2026-11-08|247038|3126
Cottage Health|Peds|Pediatrics|SOCIAL|NextDoor_COT_CA_SB_NA_Pediatrics_Flour_NA_NA_NA_ENG|2026-06-22|2026-09-30|Ended|Data Ended|DELIVERING_AFTER_END|2026-06-23|2026-11-09|136852|1699
Cottage Health|Brand|Brand|OTT_CTV|PauseAd_COT_CA_SB_NA_Brand_CaringForCommunity_1920x1080_NA_NA_ENG|2026-09-17|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Cottage Health|Brand|Brand|OTT_CTV|PauseAd_COT_CA_SB_NA_Brand_CompassionKathy_1920x1080_NA_NA_ENG|2026-09-17|2026-12-31|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Cottage Health|Nursing|Brand (switch to nursing)|SOCIAL|BPost_COT_CA_SB_NA_Brand_Alexis15_NA_NA_NA_ENG|2026-10-29|2026-11-12|Live|Troubleshooting|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Cottage Health|MTD|MTD 10|DISPLAY|Display_COT_CA_SB_NA_MTD10_TheMost_320x50_NA_NA_ENG|2026-10-22|2026-11-30|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Cottage Health|Peds|Pediatrics|SOCIAL|PinterestStatic_COT_CA_SB_NA_Peds_TeaParty_NA_NA_NA_ENG|2026-11-04|2026-12-31|||SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Cottage Health|Peds|Pediatrics|SOCIAL|FBStatic_COT_CA_SB_NA_Peds_TeaParty_NA_NA_NA_ENG|2026-10-01|2026-12-31|||SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
Cottage Health|Recruitment|Recruitment|SOCIAL|LIStatic_COT_CA_SB_NA_Recruitment_AmyNursing_NA_NA_NA_ENG|2026-04-20|2026-11-30|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|2026-04-27|2026-11-01|1486330|42208
UCSF Health|Cancer Preference local|Cancer Preference Local|VIDEO|PVid_UCSF_CA_SF_NA_CPL_TumorBoard30_30_NA_NA_ENG|2026-10-08|2026-10-25|Live|Data Flowing|DELIVERING_AFTER_END|2026-04-27|2026-11-09|428964|8409
UCSF Health|Cancer Preference local|Cancer Preference Local|OTT_CTV|OTT_UCSF_CA_SF_NA_CPL_TumorBoard30_30_NA_NA_ENG|2026-10-08|2026-10-25|Live|Data Flowing|DELIVERING_AFTER_END|2026-04-27|2026-11-09|164409|6539
UCSF Health|BOPC - Imaging|BOPC - Imaging|DISPLAY|Display_UCSF_CA_BER_NA_Imaging_StatServices_320x50_NA_NA_ENG|2026-07-15|2026-11-30|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
UCSF Health|BOPC - Imaging|BOPC - Imaging|DISPLAY|DisplayAnimated_UCSF_CA_BER_NA_Imaging_Access_970x250_NA_NA_ENG|2026-10-13|2026-11-30|Live||SHOULD_BE_LIVE_NOT_DELIVERING|||0|0
UCSF Health|BOPC - Cancer|BOPC Cancer - Prostate|DISPLAY|DisplayAnimated_UCSF_CA_BER_NA_ProstateCancer_AniProstate_320x50_NA_NA_ENG|2026-07-15|2026-11-30|Live|Data Flowing|SHOULD_BE_LIVE_NOT_DELIVERING|||0|0"""

# UCSF CPL retargeting display: 12 never-delivered + 17 that stopped 10/31 (real pattern)
cpl_never = ["Walking_970x250","TabletConsult_300x50","TabletConsult_300x600","Walking_300x50","TabletConsult_970x250","TabletConsult_300x250",
             "TabletConsult_320x50","TabletConsult_728x90","Walking_300x600","Walking_160x600","Walking_728x90","Walking_300x250","Walking_320x50"]
cpl_stopped = [("DeskConsult_728x90",2103,15),("DeskConsult_160x600",1135,8),("Treewalkers_728x90",2068,15),("DeskConsult_970x250",0,0),
               ("Ukelele_970x250",489,4),("Ukelele_300x600",779,6),("Treewalkers_300x600",780,6),("Ukelele_300x250",8963,66),
               ("Ukelele_160x600",1204,9),("Ukelele_728x90",2156,16),("DeskConsult_300x250",9094,67),("Treewalkers_970x250",475,3),
               ("Treewalkers_300x250",8961,66),("Treewalkers_160x600",1170,9),("DeskConsult_300x600",780,6)]
rows = []
for line in G.splitlines():
    c, tab, camp, fam, nc, l, e, bs, dc, gap, fd, ld, imp, gross = line.split("|")
    rows.append(dict(client=c, sheet="", tab=tab, row_num=None, campaign_name=camp, channel=fam.title(), channel_family=fam,
                     naming_convention=nc, creative_name=nc.split("_")[6] if nc.count("_") > 6 else nc, launch_date=l, end_date=e,
                     buyer_status_raw=bs, data_confirmation_raw=dc, expected_state="ENDED" if gap.startswith("DELIVER") else "SHOULD_BE_LIVE",
                     status_conflict=None, first_delivery=fd or None, last_delivery=ld or None, data_as_of="2026-11-10",
                     datasources="", impressions_in_flight=int(imp), impressions_last_7d=0, impressions_after_end=int(imp) if gap.startswith("DELIVER") else 0,
                     gross_in_flight=float(gross), matched_to_delivery=bool(fd), gap=gap))
for n in cpl_never:
    rows.append(dict(client="UCSF Health", sheet="FY27 BrkThru external", tab="Cancer Preference local", row_num=None, campaign_name="Cancer Preference Local",
                     channel="Display", channel_family="DISPLAY", naming_convention=f"Display_UCSF_CA_SF_NA_CPL_{n}_NA_Retargeting_ENG", creative_name=n.split("_")[0],
                     launch_date="2026-10-22", end_date="2026-12-11", buyer_status_raw="", data_confirmation_raw="", expected_state="SHOULD_BE_LIVE",
                     status_conflict=None, first_delivery=None, last_delivery=None, data_as_of="2026-11-10", datasources="BrkThru",
                     impressions_in_flight=0, impressions_last_7d=0, impressions_after_end=0, gross_in_flight=0, matched_to_delivery=False, gap="SHOULD_BE_LIVE_NOT_DELIVERING"))
for n, imp, gross in cpl_stopped:
    rows.append(dict(client="UCSF Health", sheet="FY27 BrkThru external", tab="Cancer Preference local", row_num=None, campaign_name="Cancer Preference Local",
                     channel="Display", channel_family="DISPLAY", naming_convention=f"DisplayAnimated_UCSF_CA_SF_NA_CPL_{n}_NA_Retargeting_ENG", creative_name=n.split("_")[0],
                     launch_date="2026-10-22", end_date="2026-12-11", buyer_status_raw="Live", data_confirmation_raw="Data Flowing", expected_state="SHOULD_BE_LIVE",
                     status_conflict=None, first_delivery="2026-10-26", last_delivery="2026-10-31", data_as_of="2026-11-10", datasources="BrkThru",
                     impressions_in_flight=imp, impressions_last_7d=0, impressions_after_end=0, gross_in_flight=gross, matched_to_delivery=imp > 0, gap="SHOULD_BE_LIVE_NOT_DELIVERING"))
(FIX / "gaps.json").write_text(json.dumps(rows, indent=1))

# --- stages: real per-client counts from sql/stages.sql on 2026-11-11 -----------
counts = {"AdventHealth": (134,133,134,126,126), "Adventist Health": (195,192,194,172,166), "Cottage Health": (65,64,65,56,55),
          "UCSF Health": (145,145,145,128,97), "UChicago Medicine": (5,5,5,5,5)}
st = []
for c, (n, dim, pl, tb, fr) in counts.items():
    for i in range(n):
        st.append(dict(client=c, campaign_name="(see live run)", channel_family="DISPLAY", tab="", naming_convention=f"{c[:3].upper()}_ad_{i}",
                       in_dim_all=i < dim, in_placement=i < pl, in_dashboard_view=i < tb, last_delivery=None, fresh=i < fr))
(FIX / "stages.json").write_text(json.dumps(st))

# --- loader issues: representative rows from TRACKER.ISSUES, latest load ----------
iss = [
 ("UCSF Health","FY27 tracker","Campaign Tracker",6,"warn","BAD_MONEY","gross_budget: 'NET'"),
 ("UCSF Health","FY27 tracker","Orthopedic Menopause Webinar",8,"info","DATE_FROM_TEXT","launch_date: 'OG Launch Date: 10/27/2026 Relaunch Date: 11/2' read as 2026-10-27"),
 ("UCSF Health","FY27 tracker","Orthopedic Menopause Webinar",8,"warn","END_BEFORE_LAUNCH","2026-11-29 -> 2026-11-10"),
 ("AdventHealth","RMR ER 2026","Campaign Tracker",3,"info","DATE_CLAMPED","end_date: '4/31/27' read as 2027-04-30"),
 ("AdventHealth","RMR ER 2026","Internal Traffic Sheet",41,"warn","BAD_DATE","created: '100 Health Park Drive, Louisville, CO 80027'"),
 ("Cottage Health","2026 tracker","MTD 1",14,"info","AD_NAME_SHAPE","Display_COT_CA_SB_NA_Meet_the_Doctor_Dr_Stull_160x600_Learn_More_NA_ENG has 15 parts, expected [11]"),
 ("Cottage Health","2026 tracker","Urgent Care",9,"info","NO_AD_NAME","naming convention: \"Display_Cot_CA_SB_NA_UrgentCare_Life'sBigEvents_300x250_LearnMore_NA_Eng\\nDisplay\""),
 ("Cottage Health","2026 tracker","Heart",22,"info","LIVE_AFTER_END","Buyer Status Live, ended 2026-03-31"),
]
(FIX / "loader_issues.json").write_text(json.dumps([dict(client=c, sheet=s, tab=t, row_num=r, severity=sv, code=cd, detail=d) for c,s,t,r,sv,cd,d in iss], indent=1))

# --- ads: real UCSF rows with the sheet-level problems ---------------------------
def ad(**k):
    b = dict(client="UCSF Health", sheet="FY27 tracker", tab="Cancer Preference", row_num=None, campaign_name="Cancer Preference Local (CPL)", channel="Meta",
             channel_family="SOCIAL", ad_type="Video", naming_convention="", creative_name="", launch_date="2026-09-29", end_date="2026-12-11",
             buyer_status_raw="Live", data_confirmation_raw="Data Flowing", expected_state="SHOULD_BE_LIVE", landing_url="", utm_source="meta-bpd",
             utm_medium="social-paid", utm_campaign="cpl_cr", utm_content="", notes="")
    b.update(k); return b
ads = [
 ad(row_num=6, naming_convention="FBVid_UCSF_CA_SF_NA_CPL_TumorBoard30_30_NA_WeKnowCancer_ENG", utm_medium="social", landing_url="https://ucsfhealth.org/care/services/cancer?utm_source=meta-bpd&utm_medium=social&utm_campaign=cpl_cr&utm_content=tumor-board-we-know-cancer-30", expected_state="ENDED", buyer_status_raw="Ended", data_confirmation_raw="Data Ended"),
 ad(row_num=14, naming_convention="FBVid_UCSF_CA_SF_NA_CPL_MillionQuestions19s_NA_NA_NA_ENG", data_confirmation_raw="Troubleshooting", launch_date="2026-10-26"),
 ad(row_num=15, naming_convention="FBVid_UCSF_CA_SF_NA_CPL_BenchToBedside30_30_NA_NA_ENG", utm_medium="social", launch_date="2026-11-16", expected_state="SCHEDULED", buyer_status_raw="", data_confirmation_raw=""),
 ad(tab="SEM NC", row_num=3, channel="Google Search", channel_family="SEARCH", ad_type="", naming_convention="", campaign_name="CAA - Branded", launch_date="2026-09-28", data_confirmation_raw="Troubleshooting", notes="Needs to be added to the NCWA"),
 ad(tab="SEM NC", row_num=27, channel="Google Search", channel_family="SEARCH", ad_type="", naming_convention="", campaign_name="PGD - Pediatric Gastroenterology - Branded", launch_date="2026-09-30", data_confirmation_raw="Troubleshooting", notes="Needs to be added to DIM UCSF, this has been done on 10/16"),
 ad(tab="SEM NC", row_num=31, channel="Google Search", channel_family="SEARCH", ad_type="", naming_convention="", campaign_name="PHC - Pediatric Cardiology - Branded", launch_date="2026-09-23", data_confirmation_raw="Troubleshooting", notes="Needs to be added to DIM UCSF, this has been done on 10/16"),
 ad(tab="SEM NC", row_num=20, channel="Google Search", channel_family="SEARCH", ad_type="", naming_convention="", campaign_name="PBM - Pediatric BMT - Branded", launch_date="2026-10-26", data_confirmation_raw=""),
 ad(tab="SEM NC", row_num=22, channel="Google Search", channel_family="SEARCH", ad_type="", naming_convention="", campaign_name="PCB - Pediatric Cancer - Branded", launch_date="2026-10-26", data_confirmation_raw=""),
 ad(tab="SEM NC", row_num=24, channel="Google Search", channel_family="SEARCH", ad_type="", naming_convention="", campaign_name="PCL - Pediatric Leukemia - Branded", launch_date="2026-10-26", data_confirmation_raw=""),
 ad(tab="SEM NC", row_num=37, channel="Google Search", channel_family="SEARCH", ad_type="", naming_convention="", campaign_name="POR - Pediatric Orthopedic - Branded", launch_date="2026-10-28", data_confirmation_raw=""),
 ad(tab="Dentistry", row_num=12, campaign_name="Dentistry (ODC)", ad_type="Animation", naming_convention="FBAnimated_UCSF_CA_SF_NA_ODC_AniScheduling_NA_NA_V2_ENG", launch_date="2026-11-02", end_date="2027-09-13", data_confirmation_raw="", utm_campaign="odc_de"),
 ad(tab="Dentistry", row_num=13, campaign_name="Dentistry (ODC)", ad_type="Animation", naming_convention="FBAnimated_UCSF_CA_SF_NA_ODC_AniImplants_NA_NA_V2_ENG", launch_date="2026-11-02", end_date="2027-09-13", data_confirmation_raw="", utm_campaign="odc_de"),
 ad(tab="Dentistry", row_num=16, campaign_name="Dentistry (ODC)", channel="Nextdoor", ad_type="Animation", naming_convention="NextDoor_UCSF_CA_SF_NA_ODC_AniScheduling_NA_NA_NA_ENG", launch_date="2026-11-02", end_date="2027-09-13", data_confirmation_raw="", utm_source="nextdoor-bpd", utm_campaign="odc_de"),
 ad(client="AdventHealth", sheet="RMR ER 2026", tab="Internal Traffic Sheet", row_num=52, campaign_name="RMR ER", ad_type="Static", naming_convention="FBAnimated_AHF_CO_RMR_NA_ER_GlucoseTroubleNow_NA_NA_NA_ENG_NA_NA_NA_NA", launch_date="2026-11-01", end_date="2027-04-30", utm_source="", utm_medium="", utm_campaign=""),
 ad(client="AdventHealth", sheet="CFD/EFD ER 2026", tab="Internal Traffic Sheet", row_num=88, campaign_name="CFD ER", ad_type="Static", naming_convention="FBStatic_AHF_FL_CFD_NA_ER_HeartStroke_NA_NA_NA_ENG_NA_NA_NA_NA", launch_date="2026-11-01", end_date="2026-11-30", data_confirmation_raw="", landing_url="https://www.adventhealth.com/er?utm_source=meta&utm_medium=social&utm_campaign=", utm_source="", utm_medium="", utm_campaign=""),
 ad(client="Cottage Health", sheet="2026 tracker", tab="Heart", row_num=22, campaign_name="Heart", ad_type="Static", naming_convention="FBStatic_Cot_CA__NA_Heart_CoupleCar_NA_NA_NA_ENG", launch_date="2026-02-01", end_date="2026-03-31", buyer_status_raw="Live", data_confirmation_raw="Data Ended", expected_state="ENDED", utm_source="", utm_medium="", utm_campaign=""),
]
(FIX / "ads.json").write_text(json.dumps(ads, indent=1))

# --- weekly KPI: two real-shaped series (illustrative numbers, not confirmed client data)
wk = []
for i, (imp, clk) in enumerate([(210000,1490),(205000,1470),(198000,1410),(201000,1430),(199000,1400),(204000,1450),(197000,1390),(203000,790),(199000,440)]):
    wk.append(dict(client="UChicago Medicine", campaign="Neuro", channel="Meta", datasource="Facebook", week=f"2026-{9 if i<4 else 10 if i<8 else 11:02d}-{[7,14,21,28,5,12,19,26,2][i]:02d}", impressions=imp, clicks=clk, gross=1800, completes=0, views=0))
for i, (imp, clk) in enumerate([(50000,520),(80000,610),(120000,890)]):
    wk.append(dict(client="Adventist Health", campaign="Cardiology", channel="Meta", datasource="Facebook", week=f"2026-10-{19+7*i:02d}" if i < 2 else "2026-11-02", impressions=imp, clicks=clk, gross=900, completes=0, views=0))
(FIX / "weekly_kpi.json").write_text(json.dumps(wk, indent=1))
(FIX / "pacing.json").write_text("[]")
print("fixtures written:", sorted(p.name for p in FIX.iterdir()))
