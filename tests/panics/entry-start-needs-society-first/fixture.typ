// expected: display_entry_society_first must be true to use cv-entry-start

#import "/src/lib.typ": cv
#import "/src/cv.typ": cv-entry-start
#import "/tests/common.typ": metadata-role-first

#show: cv.with(metadata-role-first)

#cv-entry-start(society: [Acme], location: [SF])
