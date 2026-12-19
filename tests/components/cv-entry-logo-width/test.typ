// [layout.entry] logo_width sets the logo column of both entry layouts:
// cv-entry-start and cv-entry get the same fixed-width logo column.

#import "/src/cv.typ": cv-entry, cv-entry-continued, cv-entry-start, cv-metadata
#import "/src/utils/styles.typ": _regular-colors
#import "/tests/common.typ": minimal-metadata, test-font-list

#let metadata-with-logo-width = (
  ..minimal-metadata,
  layout: (
    ..minimal-metadata.layout,
    entry: (
      display_entry_society_first: true,
      display_logo: true,
      logo_width: "1.2cm",
    ),
  ),
)

#set page(width: 16cm, height: auto, margin: 0.5cm)
#set text(font: test-font-list, size: 9pt, fill: _regular-colors.lightgray)
#cv-metadata.update(metadata-with-logo-width)

#cv-entry-start(
  society: [XYZ Corporation],
  location: [San Francisco, CA],
  logo: image("/template/assets/logos/xyz_corp.png"),
)
#cv-entry-continued(
  title: [Data Scientist],
  date: [2020 -- 2022],
)
#cv-entry(
  title: [Data Analyst],
  society: [ABC Company],
  date: [2017 -- 2020],
  location: [New York, NY],
  logo: image("/template/assets/logos/abc_company.png"),
)
