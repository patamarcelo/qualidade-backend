from django.core.management.base import BaseCommand, CommandError

from diamante.services.agrofit import AgrofitError, sync_catalog


class Command(BaseCommand):
    help = "Sincroniza o catálogo Agrofit completo no PostgreSQL."

    def add_arguments(self, parser):
        parser.add_argument("--if-due", action="store_true",
                            help="Atualiza somente se o catálogo estiver vazio ou tiver dez dias.")

    def handle(self, *args, **options):
        try:
            result = sync_catalog(force=not options["if_due"])
        except AgrofitError as exc:
            raise CommandError(str(exc)) from exc
        if result["status"] == "busy":
            self.stdout.write(self.style.WARNING("Outra sincronização está em andamento."))
        elif result["status"] == "skipped":
            self.stdout.write("Catálogo atualizado: " + result["last_sync"])
        else:
            self.stdout.write(self.style.SUCCESS(
                "Agrofit sincronizado: {total} produtos; {inactivated} inativados.".format(**result)
            ))
