// expected: 'inject_ai_prompt' has been removed since v3

#import "/src/lib.typ": letter
#import "/tests/common.typ": minimal-metadata

#let bad = (
  ..minimal-metadata,
  inject: (inject_ai_prompt: true),
)

#show: letter.with(bad, date: "2026-01-01")
