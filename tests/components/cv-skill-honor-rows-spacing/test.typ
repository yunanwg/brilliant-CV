// Skill and honor rows sit close together, but only next to each other: the
// gap after the last row is the normal one. Covers each component that ends a
// run of rows, and a page break between two rows.

#import "/src/cv.typ": (
  cv-entry, cv-honor, cv-metadata, cv-publication, cv-section, cv-skill,
  cv-skill-tag, cv-skill-with-level,
)
#import "/src/utils/styles.typ": _regular-colors
#import "/tests/common.typ": minimal-metadata, test-font-list

#set page(width: 16cm, height: auto, margin: 0.5cm)
#set text(font: test-font-list, size: 9pt, fill: _regular-colors.lightgray)
#cv-metadata.update(minimal-metadata)

// Row -> row is tight; row -> skill tag -> row keeps the normal gaps.
#cv-section("Skills")
#cv-skill(type: [Languages], info: [English, French])
#cv-skill-with-level(type: [Python], level: 4, info: [Advanced])
#cv-skill-tag([SQL])
#cv-skill(type: [Tools], info: [Git, Docker])

// Row -> entry.
#cv-entry(
  title: [Data Scientist],
  society: [Acme],
  date: [2020 -- 2022],
  location: [Remote],
)

// Row -> section.
#cv-section("Honors")
#cv-honor(date: [2022], title: [Award], issuer: [Acme], location: [Online])
#cv-honor(date: [2021], title: [Prize], issuer: [Beta], location: [Remote])

// Row -> publication.
#cv-section("Publications")
#cv-honor(date: [2020], title: [Grant], issuer: [Gamma], location: [Online])
#cv-publication(
  bib: bibliography("/template/assets/publications.bib"),
  key-list: ("smith2020",),
  ref-full: false,
)

// Row -> page break -> row: the second row starts at the top margin.
#cv-section("Certificates")
#cv-honor(date: [2019], title: [Certificate], issuer: [Delta])
#pagebreak()
#cv-honor(date: [2018], title: [Course], issuer: [Epsilon])
