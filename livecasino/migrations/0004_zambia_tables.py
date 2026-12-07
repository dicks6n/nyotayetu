from django.db import migrations

RENAMES = {  # old slug -> new fields (Zambian names, kwacha limits)
    "nyota-roulette": dict(slug="victoria-falls-roulette", name="Victoria Falls Roulette",
                           tagline="European single-zero · racetrack bets", min_bet=1, max_bet=50000),
    "speed-roulette": dict(slug="speed-roulette", name="Speed Roulette", tagline="Same wheel, faster rounds",
                           min_bet=1, max_bet=10000),
    "safari-baccarat": dict(slug="copperbelt-baccarat", name="Copperbelt Baccarat", tagline="Punto banco · pairs pay 11:1",
                            min_bet=1, max_bet=100000),
    "andar-bahar-pwani": dict(slug="zambezi-andar-bahar", name="Zambezi Andar Bahar",
                              tagline="Joker up — which side matches first?", min_bet=1, max_bet=20000),
    "kilimanjaro-sic-bo": dict(slug="luangwa-sic-bo", name="Luangwa Sic Bo", tagline="Three dice · totals up to 60:1",
                               min_bet=1, max_bet=20000),
}


def forwards(apps, schema_editor):
    LiveTable = apps.get_model("livecasino", "LiveTable")
    for old, fields in RENAMES.items():
        LiveTable.objects.filter(slug=old).update(**fields)


def backwards(apps, schema_editor):
    LiveTable = apps.get_model("livecasino", "LiveTable")
    for old, fields in RENAMES.items():
        LiveTable.objects.filter(slug=fields["slug"]).update(slug=old)


class Migration(migrations.Migration):
    dependencies = [("livecasino", "0003_remove_dealers")]
    operations = [migrations.RunPython(forwards, backwards)]
