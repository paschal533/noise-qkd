import ../config.nims

# stdout carries only the contract lines (LOCAL, READY, PEER, SENT, RECV,
# NOISE_QKD_OK), so Chronicles logs from the library go to stderr.
switch("define", "chronicles_sinks=textlines[stderr]")
