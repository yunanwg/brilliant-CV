// expected: display_entry_society_first must be true to use cv-entry-continued

#import "/src/lib.typ": cv
#import "/src/cv.typ": cv-entry-continued
#import "/tests/common.typ": metadata-role-first

#show: cv.with(metadata-role-first)

#cv-entry-continued(title: [Data Scientist], date: [2024])
