import ../config.nims
import strutils, os

--threads:
  on
--opt:
  speed
--d:
  metrics
--d:
  withoutPCRE
--d:
  libp2p_testing
--d:
  unittestPrintTime

# As in nim-libp2p's tests: unless the caller chose a Chronicles setup, log at
# TRACE into a sink that discards, so that the log statements are compiled and
# run too.
var hasChroniclesParam = false
for param in 0 ..< system.paramCount():
  if "chronicles" in system.paramStr(param):
    hasChroniclesParam = true

if not hasChroniclesParam:
  let modulePath = currentSourcePath.parentDir / "stublogger"
  switch("import", modulePath)
  switch("define", "chronicles_sinks=textlines[stdout],json[dynamic]")
  switch("define", "chronicles_log_level=TRACE")
  switch("define", "chronicles_runtime_filtering=on")
