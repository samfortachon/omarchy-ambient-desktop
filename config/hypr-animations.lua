-- >>> samfortachon.ambient-desktop >>>
-- Let Slant drive its own 60fps shader open/close animation without compositor double-fade.
hl.layer_rule({ match = { namespace = "omarchy-slant" }, no_anim = true, animation = "none" })

-- Match window resize/move smoothness with the auto-hiding bottom bar (600ms).
hl.curve("barSmooth", { type = "bezier", points = { { 0.22, 1 }, { 0.36, 1 } } })
hl.animation({ leaf = "windowsMove", enabled = true, speed = 5.8, bezier = "barSmooth" })
-- <<< samfortachon.ambient-desktop <<<
