import os
from django.conf import settings
from django.core.files.base import File
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.apps import apps

EXCLUDED_PREFIXES = (
    "livreurs/cni/",
    "livreurs/selfies/",
)

class Command(BaseCommand):
    help = "Migre les anciens fichiers media locaux référencés en base vers le stockage par défaut (S3)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Simule la migration sans rien envoyer sur S3.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        local_media_root = getattr(settings, "LOCAL_MEDIA_ROOT", None) or os.path.join(
            settings.BASE_DIR, "media"
        )

        copied = 0
        already_on_s3 = 0
        missing_locally = 0

        for model in apps.get_models():
            file_fields = [
                f
                for f in model._meta.get_fields()
                if f.get_internal_type() in ("FileField", "ImageField")
            ]
            if not file_fields:
                continue

            for obj in model.objects.iterator():
                for field in file_fields:
                    field_file = getattr(obj, field.name)
                    if not field_file or not field_file.name:
                        continue
                   
                    # Nettoie un éventuel préfixe "media/" redondant si présent en base
                    rel_name = field_file.name.lstrip("/")
                    if rel_name.startswith("media/"):
                        rel_name = rel_name[len("media/") :]
                        
                    if rel_name.startswith(EXCLUDED_PREFIXES):
                        self.stdout.write(
                        self.style.WARNING(f"[EXCLU SENSIBLE] {rel_name}")
                        )
                        continue

                    if default_storage.exists(rel_name):
                        already_on_s3 += 1
                        continue

                    local_path = os.path.join(local_media_root, rel_name)
                    if not os.path.exists(local_path):
                        missing_locally += 1
                        self.stdout.write(
                            self.style.WARNING(
                                f"[MANQUANT LOCAL] {model._meta.label}.{field.name} "
                                f"(pk={obj.pk}): {local_path}"
                            )
                        )
                        continue

                    if dry_run:
                        self.stdout.write(
                            f"[DRY-RUN] Copierait {local_path} -> media/{rel_name}"
                        )
                    else:
                        with open(local_path, "rb") as f:
                            default_storage.save(rel_name, File(f))
                        self.stdout.write(
                            self.style.SUCCESS(f"[COPIÉ] media/{rel_name}")
                        )
                    copied += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Terminé : {copied} copiés, {already_on_s3} déjà sur S3, "
                f"{missing_locally} introuvables en local."
            )
        )