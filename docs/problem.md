# Problem research: the farms a forest map gets wrong

Source IDs refer to `sources.md`. This document is background for building and pitching; it is not legal advice, and the regulation's consolidated text and the Commission's current guidance take precedence over any summary here.

## The regulation in one page

The EU Deforestation Regulation, Regulation (EU) 2023/1115, covers seven commodities (cattle, cocoa, coffee, oil palm, rubber, soy, wood) and products made from them. To place them on the EU market, an operator must show they were produced on land that was not deforested after **31 December 2020**, and were produced legally.

**It starts now.** After two postponements the regulation applies from **30 December 2026** to large and medium operators and to traders, and from 30 June 2027 to micro and small operators [E1]. The Commission's May 2026 simplification package confirmed there would be no further delay [E2], and at a European Parliament debate on 16 December 2026 neither the Council nor the Commission announced one [E3]. The hackathon deadline is the day after the regulation begins to apply; judging runs through its first week.

**Every plot must be located.** Geolocation means latitude and longitude with at least six decimal digits for every plot where the commodity was produced. A plot above four hectares (for commodities other than cattle) needs a polygon; a smaller plot can be a single point [E7]. Operators upload these as GeoJSON, in WGS 84, to the EU Information System, which truncates coordinates to six decimals [E8].

**Country risk changes the work, not the data.** The Commission benchmarks countries as low, standard or high risk. Sourcing from a low-risk country allows simplified due diligence: the operator must still collect the information, including geolocation, but need not assess and mitigate risk unless it learns of something pointing to non-compliance [E4, E5]. Authorities check at least 1% of operators for low-risk sourcing, 3% for standard and 9% for high [E4].

**The 2025–2026 simplifications moved the burden upstream.** The due diligence statement is filed by the operator who first places the product on the market; downstream operators mostly pass on reference numbers; micro and small primary operators in low-risk countries file a one-time simplified declaration [E9]. For a producing country outside the EU, the practical effect is unchanged: the EU importer needs plot-level data from every grower.

**Penalties are large.** Maximum fines are set at no less than 4% of the operator's EU turnover [E6]. Importers therefore push the risk down the chain: a supplier whose plots raise questions is the easiest thing to drop.

## Why this lands hard on Indian coffee

- India has between 300,000 and 400,000 coffee growers; about 99% are small growers [I4]. One 2019 study using Coffee Board data counted roughly 366,000 holdings across Karnataka, Kerala and Tamil Nadu, 99% of them under ten hectares [I1, excerpt].
- About 70% of India's coffee is exported. Estimates of the EU's share of those exports range from about 45% [I2] to about 60% [I3, a vendor's press release citing industry estimates]. Exports reached a reported USD 2.13 billion in 2025–26 [I3].
- India is benchmarked low risk under Implementing Regulation (EU) 2025/1093 [E6]. That simplifies the importer's risk assessment. It does not remove the duty to geolocate every plot [E5].
- The Coffee Board has added an EUDR module to its India Coffee App so growers can upload documents and coordinates [I4]. Board officials say this spares growers private services charging up to USD 35 per tonne of exported coffee [I1, excerpt].
- Kodagu (Coorg) alone grows roughly 38–43% of India's coffee, with about a third of the district under the crop [I5, I6]. Many estates are around a century old and are multi-storeyed agroforestry: coffee under a canopy of native and planted shade trees [I5, I7].

## The specific failure: shade looks like forest

Coffee, cocoa and rubber are often grown under trees. From orbit, a mature shade-coffee estate and a forest are both closed green canopy.

**The EU's own map says so.** The Joint Research Centre's global forest-cover map for 2020 (GFC2020) is the reference the Commission offers for the cutoff year. The JRC's technical report states that the map shows high errors for cocoa and coffee, and notes discrepancies with regional maps of cocoa, coffee and, in places, rubber plantations [F1]. Later versions have targeted exactly this confusion [F5]; Version 4 was released on 19 October 2026 [F7].

**Independent studies agree.** A 2025 paper in *People and Nature* reports that, in an Indonesian study, the probability that an agroforestry garden producing coffee, cocoa or rubber is wrongly mapped as forest was two-thirds, and that the EU maps show about 12% more forest in 2020 than national data compiled by the FAO [F2]. A 2026 tree-crop mapping study found that small coffee plots interspersed with shade trees "frequently remain labeled as forest" in GFC2020 Version 2 [F3].

**The map has no legal force, and that is the problem.** The JRC describes GFC2020 as non-mandatory, non-exclusive and not legally binding [F8], and has written that a plot coinciding with mapped forest "does not legally imply deforestation" [F9]. The regulation's own definitions point the same way: agricultural plantations, including agroforestry systems where crops are grown under tree cover, fall under agricultural use and outside the definition of forest (Article 2; read the consolidated text). But screening software does not read definitions. It intersects polygons with maps. When the intersection is non-empty, the burden moves to the grower. The JRC report says it is up to the operator to provide evidence in such cases [F1].

**This is now reported from India.** Compliance vendors warn that satellite forest maps can flag shade-grown coffee and rubber, "leaving farmers to prove their trees are not forest" [I1, excerpt]. A trade publication headlined its November coverage "India's coffee and rubber have six weeks to prove they're not forest" [I2]. A coffee-traceability vendor advises exporters to tie land records and Coffee Board registration to each polygon to rebut automated alerts [F6]. An NGO working with Latin American growers describes the same pattern: official maps classify a grower's agroforestry plots as forest in 2020, "falsely suggesting that his coffee was planted on recently deforested land" [F4].

**Canopy inside estates really does change.** Research in Kodagu finds that most tree-cover change happens on private estates through management decisions: replacing native shade trees with silver oak, opening the canopy, harvesting planted timber [I5, I7]. Each can register as tree-cover loss in a global change product. Some of it is ordinary husbandry on land that has been a plantation for decades. Some of it may be real conversion at an estate's edge. A screening tool cannot tell which.

## What a grower needs, and what exists

To answer a flag, someone has to establish two things about a plot:

1. **The land was already in agricultural use on or before 31 December 2020.** This is documentary: a land record that lists the crop for a year before the cutoff, a commodity-board registration, dated sales or certification records.
2. **Nothing since then looks like conversion of forest.** This is observational: the canopy over the plot has been continuous since the cutoff, or any dip recovered; and the mapped boundary does not reach into land that was cleared.

Neither is sufficient alone. Satellite continuity cannot show what grows beneath the canopy or when it was planted: coffee planted under intact forest after 2020 looks identical from above. A land record names a survey number, not a boundary: an estate that has expanded past its record will show a mapped area larger than the recorded extent.

Today this work is done by hand, plot by plot, by exporters' staff or paid consultants, in the weeks around a shipment. The existing software falls into two groups (details in [prior-art.md](prior-art.md)): platforms that collect coordinates and raise flags, and methodology projects that aim to map agroforestry better. No tool found assembles the rebuttal: the per-plot file that pairs the observation with the documents, states what it does and does not show, and refuses when the evidence points the other way.

## Numbers to use, and how to phrase them

| Claim | Phrase it as | Source |
|---|---|---|
| EUDR start | "applies from 30 December 2026 to large and medium operators" | E1, E2, E3 |
| Indian growers | "300,000 to 400,000 coffee growers, about 99% of them small growers" | I4 |
| Export dependence | "about 70% of India's coffee is exported; estimates of the EU's share range from about 45% to 60%" | I2, I3 |
| Map error | "the JRC's own report says its 2020 forest map shows high errors for cocoa and coffee" | F1 |
| Agroforestry misclassification | "in one Indonesian study, two-thirds of coffee, cocoa and rubber agroforestry gardens were mapped as forest" | F2 |
| Fines | "maximum fines of at least 4% of EU turnover" | E6 |
| Kodagu | "roughly 40% of India's coffee, about a third of the district under the crop" | I5, I6 |

Do not say the map "is wrong about Indian coffee" as a measured fact. No source read here quantifies the error rate of GFC2020 in Kodagu. Spike S3 counts how many mapped orchards Version 3 flags, and the submission reports that count and names the version.

## Things to check again before recording the video

- That the regulation did begin to apply on 30 December (a last-minute change is unlikely but has happened twice).
- The current edition of the EUDR GeoJSON description [E8].
- Whether a newer GFC2020 version than Version 4 has been released [F8].
