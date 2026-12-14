"""Fixed, spectator-safe surprises. Only provider labels travel between visits."""

from typing import Literal, get_args

Prank = Literal["none", "whoopee_cushion", "reverse_toilet_paper", "sticky_seat",
                "fake_spider", "automatic_disco", "confetti_flush", "squeaky_door"]

# A prank goes off on the first successful matching operation.
PRANKS = {
    "whoopee_cushion": ("sit_down", "A spectacular fart echoed across the station. Whoopee cushion!"),
    "reverse_toilet_paper": ("enter_toilet", "Someone fitted the toilet roll backwards."),
    "sticky_seat": ("stand_up", "The sticky seat nearly came with you. You're free now."),
    "fake_spider": ("sit_down", "A spider dropped from the ceiling. Luckily it's plastic."),
    "automatic_disco": ("shit", "The stall has turned into a disco."),
    "confetti_flush": ("flush", "The flush just fired a confetti cannon."),
    "squeaky_door": ("enter_toilet", "The door squeaked loud enough to announce your arrival."),
}
assert set(get_args(Prank)) == {"none", *PRANKS}

BUTTON = {
    "disco": (20, "The lights dim. Welcome to the smallest disco in the station."),
    "unlock": (15, "Click! The door is wide open."),
    "announcement": (15, "The station PA says 'Attention please. Stall 01 has pressed the button.'"),
    "paper_launch": (15, "The dispenser fired the rest of the roll into the air!"),
    "blackout": (10, "The lights went out. They'll come back on their own."),
    "countdown": (10, "A countdown has started. What happens at zero?"),
    "confetti": (5, "Confetti rains down from the ceiling."),
    "mystery": (5, "Something clicked under the seat. Nothing else happened. Yet."),
    "ejection": (5, "You found the eject button. You've been kicked out!"),
}


def button_effect(rng):
    return rng.choices(list(BUTTON), weights=[weight for weight, _ in BUTTON.values()])[0]
