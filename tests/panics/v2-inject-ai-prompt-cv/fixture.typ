// expected: 'inject_ai_prompt' has been removed since v3

#import "/src/lib.typ": cv
#import "/tests/common.typ": minimal-metadata

#let bad = (
  ..minimal-metadata,
  inject: (inject_ai_prompt: true),
)

#show: cv.with(bad)
