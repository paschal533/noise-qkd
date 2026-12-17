# The package root is on the path, so `import noise_qkd/...` works from the
# tests, the demo and the benchmark.
switch("path", thisDir())

# The settings nim-libp2p builds with.
switch("warningAsError", "BareExcept:on")
switch("warningAsError", "CaseTransition:on")
switch("warningAsError", "CStringConv:on")
switch("warningAsError", "Deprecated:on")
switch("warningAsError", "ImplicitDefaultValue:on")
switch("warningAsError", "LockLevel:on")
switch("warningAsError", "ObservableStores:on")
switch("warningAsError", "ProveField:on")
switch("warningAsError", "ResultShadowed:on")
switch("warningAsError", "UnreachableCode:on")
switch("warningAsError", "UnreachableElse:on")
switch("warningAsError", "UnusedImport:on")
switch("warningAsError", "UseBase:on")
switch("hintAsError", "CondTrue:on")
switch("hintAsError", "ConvFromXtoItselfNotNeeded:on")
switch("hintAsError", "DuplicateModuleImport:on")
switch("hintAsError", "XCannotRaiseY:on")

--styleCheck:
  usages
--styleCheck:
  error
--mm:
  refc

if defined(windows) and not defined(vcc):
  --define:
    nimRawSetjmp

# Dependencies. `local.paths` (not in git) points at checkouts on this
# machine; without it the paths `nimble setup` writes are used.
when withDir(thisDir(), system.fileExists("local.paths")):
  include "local.paths"
elif withDir(thisDir(), system.fileExists("nimble.paths")):
  include "nimble.paths"
