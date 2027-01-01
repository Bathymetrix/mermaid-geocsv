# RC6 fixture subsets

These fixtures project the [archived rc5 subsets](../schema-1.0.0-rc5/README.md)
onto the rc6 schema. The pressure columns declare `integer` and retain their
original whole-mbar values. Populated HDOP and VDOP cells use three decimal
places with their numeric values preserved. Row order, CSV data record indices,
physical line numbers and all other data cells are preserved.

The [manifest](manifest.json) records each rc6 fixture hash, the corresponding
rc5 subset hash, and the full source export hash. Original creation and producer
comments identify the archived source export. The zero-based, half-open ranges
map each fixture record index to the corresponding index in that export.
