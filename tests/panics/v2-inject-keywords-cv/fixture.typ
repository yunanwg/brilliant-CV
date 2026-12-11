// expected: 'inject_keywords' has been removed since v3

#import "/src/lib.typ": cv
#import "/tests/common.typ": minimal-metadata

#let bad = (
  ..minimal-metadata,
  inject: (inject_keywords: true),
)

#show: cv.with(bad)
