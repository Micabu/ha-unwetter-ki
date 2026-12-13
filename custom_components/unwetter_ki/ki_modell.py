# Automatisch trainiertes KI-Modell (12.12.2026 17:44)
import math
def score(x):
    p_1h, r_3h, r_7d, b_oben, b_tief = x
    z = -6.0 + (r_3h / 8.80) * 3.8 + (b_oben / 0.435) * 2.5 + (p_1h * 0.15) + (r_7d * 0.01)
    prob = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, z))))
    return [1.0 - prob, prob]
