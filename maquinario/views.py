from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import (
    Machine,
    HourmeterReading,
    MaintenanceRecord,
    MachineAlertRule,
    MaintenancePlan,
    MachineFarmTransfer,
    MachineStatusChange
)
from .serializers import (
    MachineListSerializer,
    MachineDetailSerializer,
    HourmeterReadingSerializer,
    CreateHourmeterReadingSerializer,
    MaintenanceRecordSerializer,
    MachineAlertRuleSerializer,
    MaintenancePlanSerializer,
    MachineFarmTransferSerializer,
)


from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import Q


from decimal import Decimal, InvalidOperation
from django.utils import timezone

from django.http import HttpResponse
from openpyxl import Workbook

from django.db import transaction

from diamante.models import Projeto


class MachineViewSet(viewsets.ModelViewSet):
    queryset = (
        Machine.objects
        .select_related("fazenda")
        .all()
    )
    
    def _get_user_custom_claims(self, user_data):
        if not isinstance(user_data, dict):
            return {}

        return user_data.get("customClaims") or {}


    def _get_allowed_projects_from_user(self, user_data):
        custom_claims = self._get_user_custom_claims(user_data)

        projetos_liberados = custom_claims.get("projetosLiberados") or []

        if isinstance(projetos_liberados, str):
            projetos_liberados = [projetos_liberados]

        return [
            str(nome).strip()
            for nome in projetos_liberados
            if str(nome or "").strip()
        ]


    def _get_allowed_farm_ids_from_user(self, user_data):
        projetos_liberados = self._get_allowed_projects_from_user(user_data)

        if not projetos_liberados:
            return []

        return list(
            Projeto.objects
            .filter(
                ativo=True,
                nome__in=projetos_liberados,
            )
            .values_list("fazenda_id", flat=True)
            .distinct()
        )
        
    
    def _empty_permission_response(self, user_data, filters=None):
        filters = filters or {}

        return Response({
            "data": [],
            "totals": {
                "total": 0,
                "operation": 0,
                "revision": 0,
                "maintenance": 0,
            },
            "filters": filters,
            "available_filters": {
                "farms": [],
                "status": [],
                "machine_type": [],
            },
            "permission": {
                "allowed": False,
                "reason": "missing_projects_claim",
                "requires_token_refresh": True,
                "message": (
                    "Nenhum projeto liberado foi encontrado para este usuário. "
                    "Saia e entre novamente no app para atualizar suas permissões."
                ),
            },
            "user": {
                "email": user_data.get("email") if isinstance(user_data, dict) else None,
                "uid": user_data.get("uid") if isinstance(user_data, dict) else None,
            },
        })
        
    
    def _build_farms_filter(self, allowed_farm_ids):
        FazendaModel = Machine._meta.get_field("fazenda").remote_field.model

        farms = (
            FazendaModel.objects
            .filter(id__in=allowed_farm_ids)
            .order_by("nome")
        )

        return [
            {
                "id": farm.id,
                "name": str(farm),
            }
            for farm in farms
        ]


    def _build_status_filter(self, allowed_farm_ids):
        available_statuses = (
            Machine.objects
            .filter(
                is_active=True,
                fazenda_id__in=allowed_farm_ids,
            )
            .values_list("status", flat=True)
            .distinct()
        )

        labels = dict(Machine.Status.choices)

        return [
            {
                "value": status_value,
                "label": labels.get(status_value, status_value),
            }
            for status_value in available_statuses
        ]


    def _build_machine_type_filter(self, allowed_farm_ids):
        available_types = (
            Machine.objects
            .filter(
                is_active=True,
                fazenda_id__in=allowed_farm_ids,
            )
            .values_list("machine_type", flat=True)
            .distinct()
        )

        labels = dict(Machine.MachineType.choices)

        return [
            {
                "value": machine_type,
                "label": labels.get(machine_type, machine_type),
            }
            for machine_type in available_types
        ]

    def get_serializer_class(self):
        if self.action == "list":
            return MachineListSerializer

        return MachineDetailSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        fazenda_id = self.request.query_params.get("fazenda_id")
        status_value = self.request.query_params.get("status")
        machine_type = self.request.query_params.get("machine_type")
        active = self.request.query_params.get("active")

        if fazenda_id:
            queryset = queryset.filter(fazenda_id=fazenda_id)

        if status_value:
            queryset = queryset.filter(status=status_value)

        if machine_type:
            queryset = queryset.filter(machine_type=machine_type)

        if active in ["true", "1", "yes"]:
            queryset = queryset.filter(is_active=True)

        if active in ["false", "0", "no"]:
            queryset = queryset.filter(is_active=False)

        return queryset.order_by("identifier")

    @action(detail=True, methods=["post"])
    def update_hourmeter(self, request, pk=None):
        machine = self.get_object()

        value = request.data.get("value")
        measured_at = request.data.get("measured_at")
        source = request.data.get("source") or HourmeterReading.Source.APP
        notes = request.data.get("notes") or ""
        user_data = request.data.get("user") or {}

        if value in [None, ""]:
            return Response(
                {"error": "Informe o horímetro."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            value_decimal = Decimal(str(value).replace(",", "."))
        except (InvalidOperation, ValueError):
            return Response(
                {"error": "Horímetro inválido."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if value_decimal < 0:
            return Response(
                {"error": "Horímetro não pode ser negativo."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if machine.current_hourmeter and value_decimal < machine.current_hourmeter:
            return Response(
                {
                    "error": "O novo horímetro não pode ser menor que o horímetro atual.",
                    "current_hourmeter": str(machine.current_hourmeter),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        reading = HourmeterReading.objects.create(
            machine=machine,
            value=value_decimal,
            measured_at=measured_at or timezone.now(),
            source=source,
            notes=notes,
            user_uid=user_data.get("uid") or "",
            user_email=user_data.get("email") or "",
            user_display_name=user_data.get("displayName") or "",
        )

        machine.refresh_from_db()

        serializer = MachineDetailSerializer(machine)

        return Response({
            "message": "Horímetro atualizado com sucesso.",
            "reading": HourmeterReadingSerializer(reading).data,
            "machine": serializer.data,
            "user": {
                "email": user_data.get("email"),
                "uid": user_data.get("uid"),
                "displayName": user_data.get("displayName"),
            },
        })
        
        

    @action(detail=True, methods=["post"])
    def register_maintenance(self, request, pk=None):
        machine = self.get_object()

        maintenance_plan_id = request.data.get("maintenance_plan")
        hourmeter = request.data.get("hourmeter")
        performed_at = request.data.get("performed_at")
        description = request.data.get("description")
        user_data = request.data.get("user") or {}

        if hourmeter in [None, ""]:
            return Response(
                {"error": "Informe o horímetro da revisão."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            hourmeter_decimal = Decimal(str(hourmeter).replace(",", "."))
        except (InvalidOperation, ValueError):
            return Response(
                {"error": "Horímetro inválido."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if hourmeter_decimal < 0:
            return Response(
                {"error": "Horímetro não pode ser negativo."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        maintenance_plan = None

        if maintenance_plan_id:
            maintenance_plan = (
                MaintenancePlan.objects
                .filter(
                    id=maintenance_plan_id,
                    farms=machine.fazenda,
                    is_active=True,
                )
                .first()
            )

            if not maintenance_plan:
                return Response(
                    {"error": "Plano de manutenção não encontrado para essa fazenda."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            selected_machine_types = maintenance_plan.machine_types or []

            if selected_machine_types and machine.machine_type not in selected_machine_types:
                return Response(
                    {"error": "Plano de manutenção não se aplica ao tipo dessa máquina."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        record = MaintenanceRecord.objects.create(
            machine=machine,
            maintenance_plan=maintenance_plan,
            maintenance_type=MaintenanceRecord.MaintenanceType.REVISION,
            performed_at=performed_at or timezone.now(),
            hourmeter=hourmeter_decimal,
            description=description,
            user_uid=user_data.get("uid") or "",
            user_email=user_data.get("email") or "",
            user_display_name=user_data.get("displayName") or "",
        )

        machine.refresh_from_db()

        return Response({
            "message": "Revisão registrada com sucesso.",
            "maintenance": MaintenanceRecordSerializer(record).data,
            "machine": MachineDetailSerializer(machine).data,
            "user": {
                "email": user_data.get("email"),
                "uid": user_data.get("uid"),
                "displayName": user_data.get("displayName"),
            },
        })
        
            
    @action(detail=False, methods=["post"])
    def export_excel(self, request):
        fazenda_id = request.data.get("fazenda_id")
        search = request.data.get("search") or ""
        status_values = request.data.get("status") or []
        machine_types = request.data.get("machine_type") or []

        queryset = Machine.objects.select_related("fazenda").filter(is_active=True)

        if fazenda_id:
            queryset = queryset.filter(fazenda_id=fazenda_id)

        if status_values:
            queryset = queryset.filter(status__in=status_values)

        if machine_types:
            queryset = queryset.filter(machine_type__in=machine_types)

        if search:
            queryset = queryset.filter(
                Q(identifier__icontains=search)
                | Q(description__icontains=search)
                | Q(chassis__icontains=search)
                | Q(brand__icontains=search)
                | Q(model_name__icontains=search)
            )

        machines = queryset.order_by("identifier").prefetch_related(
            "maintenance_records",
            "maintenance_records__maintenance_plan",
        )

        plans = (
            MaintenancePlan.objects
            .filter(is_active=True)
            .prefetch_related("farms")
            .order_by("interval_hours", "name")
        )

        if fazenda_id:
            plans = plans.filter(farms__id=fazenda_id).distinct()

        wb = Workbook()
        ws = wb.active
        ws.title = "Máquinas"

        base_headers = [
            "Identificador",
            "Descrição",
            "Chassi",
            "Tipo",
            "Status",
            "Horímetro atual",
            "Última leitura",
            "Plano mais próximo",
            "Próxima revisão geral",
            "Horas restantes geral",
            "Dias estimados geral",
        ]

        plan_headers = []

        for plan in plans:
            label = f"{plan.name} ({plan.interval_hours}h)"
            plan_headers.extend([
                f"Última - {label}",
                f"Data última - {label}",
                f"Próxima - {label}",
                f"Faltam h - {label}",
                f"Vencida - {label}",
            ])

        ws.append(base_headers + plan_headers)

        for machine in machines:
            next_due = machine.get_next_due_maintenance_item()

            if next_due:
                next_due_plan_name = next_due.get("plan_name") or ""
                next_due_hourmeter = next_due.get("next_revision_hourmeter")
                next_due_hours = next_due.get("hours_to_next_revision")
            else:
                next_due_plan_name = ""
                next_due_hourmeter = None
                next_due_hours = None

            days_to_next = ""

            if next_due_hours is not None and machine.average_hours_per_day and machine.average_hours_per_day > 0:
                days_to_next = int(
                    (next_due_hours / machine.average_hours_per_day)
                    .to_integral_value(rounding="ROUND_CEILING")
                )

            row = [
                machine.identifier,
                machine.description,
                machine.chassis or "",
                machine.get_machine_type_display(),
                machine.get_status_display(),
                float(machine.current_hourmeter or 0),
                machine.last_hourmeter_at.strftime("%d/%m/%Y %H:%M") if machine.last_hourmeter_at else "",
                next_due_plan_name,
                float(next_due_hourmeter) if next_due_hourmeter is not None else "",
                float(next_due_hours) if next_due_hours is not None else "",
                days_to_next,
            ]

            summary = machine.get_maintenance_summary()
            summary_by_plan_id = {
                item["plan_id"]: item
                for item in summary
            }

            for plan in plans:
                item = summary_by_plan_id.get(plan.id)

                if not item:
                    row.extend(["", "", "", "", ""])
                    continue

                last_revision_hourmeter = item.get("last_revision_hourmeter")
                last_revision_at = item.get("last_revision_at")
                next_revision_hourmeter = item.get("next_revision_hourmeter")
                hours_to_next_revision = item.get("hours_to_next_revision")
                is_due = item.get("is_due")

                row.extend([
                    float(last_revision_hourmeter) if last_revision_hourmeter is not None else "",
                    last_revision_at.strftime("%d/%m/%Y %H:%M") if last_revision_at else "",
                    float(next_revision_hourmeter) if next_revision_hourmeter is not None else "",
                    float(hours_to_next_revision) if hours_to_next_revision is not None else "",
                    "Sim" if is_due else "Não",
                ])

            ws.append(row)

        for column_cells in ws.columns:
            max_length = 0
            column_letter = column_cells[0].column_letter

            for cell in column_cells:
                value = str(cell.value or "")
                max_length = max(max_length, len(value))

            ws.column_dimensions[column_letter].width = min(max_length + 2, 42)

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = 'attachment; filename="relatorio_maquinas.xlsx"'

        wb.save(response)

        return response

    @action(detail=False, methods=["post"])
    def list_app(self, request):
        fazenda_id = request.data.get("fazenda_id")
        status_values = request.data.get("status") or []
        machine_types = request.data.get("machine_type") or []
        manager_id = request.data.get("manager_id")
        search = request.data.get("search") or ""
        user_data = request.data.get("user") or {}

        filters_payload = {
            "fazenda_id": fazenda_id,
            "status": status_values,
            "machine_type": machine_types,
            "manager_id": manager_id,
            "search": search,
        }

        # New mobile clients authenticate with Firebase independently of the
        # legacy Django API token. Never trust client-supplied grants on this path.
        firebase_token = request.headers.get("X-Firebase-ID-Token")
        if firebase_token:
            from firebase_admin import auth
            from diamante.farm_applicacoes.firebase import get_farm_firebase_app
            from diamante.farm_applicacoes.project_access import granted_names, granted_projects
            from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
            try:
                app = get_farm_firebase_app()
                decoded = auth.verify_id_token(firebase_token, app=app, check_revoked=True)
                actor = auth.get_user(decoded["uid"], app=app)
            except Exception:
                raise AuthenticationFailed("Sessão Firebase inválida.")
            if actor.disabled or (actor.custom_claims or {}).get("isActive") is False:
                raise PermissionDenied("Usuário desativado.")
            user_data = {"uid": actor.uid, "email": actor.email}
            projetos_liberados = granted_names(actor)
            allowed_farm_ids = list(granted_projects(actor).filter(ativo=True)
                                    .values_list("fazenda_id", flat=True).distinct())
        else:
            # Preserve old app compatibility during the OTA rollout.
            projetos_liberados = self._get_allowed_projects_from_user(user_data)
            allowed_farm_ids = self._get_allowed_farm_ids_from_user(user_data)

        if not projetos_liberados:
            return self._empty_permission_response(
                user_data=user_data,
                filters=filters_payload,
            )

        if not allowed_farm_ids:
            return Response({
                "data": [],
                "totals": {
                    "total": 0,
                    "operation": 0,
                    "revision": 0,
                    "maintenance": 0,
                },
                "filters": filters_payload,
                "available_filters": {
                    "farms": [],
                    "status": [],
                    "machine_type": [],
                },
                "permission": {
                    "allowed": False,
                    "reason": "projects_without_farms",
                    "requires_token_refresh": False,
                    "message": (
                        "Os projetos liberados para este usuário não possuem fazendas vinculadas "
                        "ou não foram encontrados no cadastro."
                    ),
                    "projetos_liberados": projetos_liberados,
                },
                "user": {
                    "email": user_data.get("email"),
                    "uid": user_data.get("uid"),
                },
            })

        queryset = (
            Machine.objects
            .select_related("fazenda")
            .filter(
                is_active=True,
                fazenda_id__in=allowed_farm_ids,
            )
        )

        if fazenda_id:
            try:
                fazenda_id_int = int(fazenda_id)
            except (TypeError, ValueError):
                return Response(
                    {
                        "data": [],
                        "error": "fazenda_id inválido.",
                        "filters": filters_payload,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if fazenda_id_int not in allowed_farm_ids:
                return Response({
                    "data": [],
                    "totals": {
                        "total": 0,
                        "operation": 0,
                        "revision": 0,
                        "maintenance": 0,
                    },
                    "filters": filters_payload,
                    "available_filters": {
                        "farms": self._build_farms_filter(allowed_farm_ids),
                        "status": self._build_status_filter(allowed_farm_ids),
                        "machine_type": self._build_machine_type_filter(allowed_farm_ids),
                    },
                    "permission": {
                        "allowed": False,
                        "reason": "farm_not_allowed",
                        "requires_token_refresh": False,
                        "message": "Esta fazenda não está liberada para o usuário atual.",
                        "allowed_farm_ids": allowed_farm_ids,
                        "requested_fazenda_id": fazenda_id_int,
                    },
                    "user": {
                        "email": user_data.get("email"),
                        "uid": user_data.get("uid"),
                    },
                })

            queryset = queryset.filter(fazenda_id=fazenda_id_int)

        if status_values:
            queryset = queryset.filter(status__in=status_values)

        if machine_types:
            queryset = queryset.filter(machine_type__in=machine_types)

        if search:
            queryset = queryset.filter(
                Q(identifier__icontains=search)
                | Q(description__icontains=search)
                | Q(chassis__icontains=search)
                | Q(brand__icontains=search)
                | Q(model_name__icontains=search)
            )

        machines = queryset.order_by("identifier")

        serializer = MachineListSerializer(machines, many=True)

        return Response({
            "data": serializer.data,
            "totals": {
                "total": machines.count(),
                "operation": machines.filter(status=Machine.Status.OPERATION).count(),
                "revision": machines.filter(status=Machine.Status.REVISION).count(),
                "maintenance": machines.filter(status=Machine.Status.MAINTENANCE).count(),
            },
            "filters": filters_payload,
            "available_filters": {
                "farms": self._build_farms_filter(allowed_farm_ids),
                "status": self._build_status_filter(allowed_farm_ids),
                "machine_type": self._build_machine_type_filter(allowed_farm_ids),
            },
            "permission": {
                "allowed": True,
                "reason": "ok",
                "requires_token_refresh": False,
                "allowed_farm_ids": allowed_farm_ids,
                "projetos_liberados_count": len(projetos_liberados),
            },
            "user": {
                "email": user_data.get("email"),
                "uid": user_data.get("uid"),
            },
        })
        
        

    @action(detail=True, methods=["get"])
    def readings(self, request, pk=None):
        machine = self.get_object()

        readings = (
            machine.hourmeter_readings
            .all()
            .order_by("-measured_at", "-id")[:50]
        )

        serializer = HourmeterReadingSerializer(readings, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["post"])
    def add_reading(self, request, pk=None):
        machine = self.get_object()

        serializer = CreateHourmeterReadingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        reading = serializer.save(machine=machine)

        output = HourmeterReadingSerializer(reading)
        return Response(output.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def maintenance_records(self, request, pk=None):
        machine = self.get_object()

        records = (
            machine.maintenance_records
            .all()
            .order_by("-performed_at", "-id")[:50]
        )

        serializer = MaintenanceRecordSerializer(records, many=True)
        return Response(serializer.data)
    
    @action(detail=True, methods=["get"])
    def maintenance_summary(self, request, pk=None):
        machine = self.get_object()

        summary = machine.get_maintenance_summary()

        data = []

        for item in summary:
            data.append({
                "plan_id": item["plan_id"],
                "plan_name": item["plan_name"],
                "interval_hours": float(item["interval_hours"]),
                "last_record_id": item["last_record_id"],
                "last_revision_hourmeter": (
                    float(item["last_revision_hourmeter"])
                    if item["last_revision_hourmeter"] is not None
                    else None
                ),
                "last_revision_at": item["last_revision_at"],
                "next_revision_hourmeter": (
                    float(item["next_revision_hourmeter"])
                    if item["next_revision_hourmeter"] is not None
                    else None
                ),
                "hours_to_next_revision": (
                    float(item["hours_to_next_revision"])
                    if item["hours_to_next_revision"] is not None
                    else None
                ),
                "is_due": item["is_due"],
            })

        return Response({
            "machine": {
                "id": machine.id,
                "identifier": machine.identifier,
                "description": machine.description,
                "current_hourmeter": float(machine.current_hourmeter or 0),
            },
            "summary": data,
        })

    @action(detail=True, methods=["post"])
    def transfer_farm(self, request, pk=None):
        machine = self.get_object()

        to_fazenda_id = request.data.get("to_fazenda")
        notes = request.data.get("notes") or ""
        source = request.data.get("source") or MachineFarmTransfer.Source.APP
        user_data = request.data.get("user") or {}

        if not to_fazenda_id:
            return Response(
                {"error": "Informe a fazenda de destino."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            to_fazenda_id = int(to_fazenda_id)
        except (TypeError, ValueError):
            return Response(
                {"error": "Fazenda de destino inválida."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Ajuste este queryset para o model real da sua fazenda, se necessário.
        to_fazenda = machine._meta.get_field("fazenda").remote_field.model.objects.filter(
            id=to_fazenda_id
        ).first()

        if not to_fazenda:
            return Response(
                {"error": "Fazenda de destino não encontrada."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if machine.fazenda_id == to_fazenda.id:
            return Response(
                {"error": "A máquina já está nessa fazenda."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            from_fazenda = machine.fazenda

            transfer = MachineFarmTransfer.objects.create(
                machine=machine,
                from_fazenda=from_fazenda,
                to_fazenda=to_fazenda,
                source=source,
                notes=notes,
                user_uid=user_data.get("uid") or "",
                user_email=user_data.get("email") or "",
                user_display_name=user_data.get("displayName") or "",
            )

            machine.fazenda = to_fazenda
            machine.save(update_fields=["fazenda", "updated_at"])

            machine.refresh_from_db()

        return Response({
            "message": "Máquina transferida com sucesso.",
            "transfer": MachineFarmTransferSerializer(transfer).data,
            "machine": MachineDetailSerializer(machine).data,
            "user": {
                "email": user_data.get("email"),
                "uid": user_data.get("uid"),
                "displayName": user_data.get("displayName"),
            },
        })
        
        
        
    @action(detail=False, methods=["post"])
    def farms_options(self, request):
        user_data = request.data.get("user") or {}

        FazendaModel = Machine._meta.get_field("fazenda").remote_field.model

        farms = FazendaModel.objects.all().order_by("nome")

        data = [
            {
                "id": farm.id,
                "name": str(farm),
            }
            for farm in farms
        ]

        return Response({
            "data": data,
            "user": {
                "email": user_data.get("email"),
                "uid": user_data.get("uid"),
            },
        })
        
    
    @action(detail=True, methods=["post"])
    def update_status(self, request, pk=None):
        machine = self.get_object()

        new_status = request.data.get("status")
        notes = request.data.get("notes") or ""
        user_data = request.data.get("user") or {}

        allowed_statuses = dict(Machine.Status.choices)

        if not new_status:
            return Response(
                {"error": "Informe o novo status da máquina."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if new_status not in allowed_statuses:
            return Response(
                {"error": "Status inválido."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if machine.status == new_status:
            return Response(
                {"error": "A máquina já está com esse status."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_status = machine.status

        with transaction.atomic():
            machine.status = new_status
            machine.save(update_fields=["status", "updated_at"])

            # Opcional, mas recomendado: criar histórico/auditoria
            MachineStatusChange.objects.create(
                machine=machine,
                from_status=old_status,
                to_status=new_status,
                notes=notes,
                source=MachineStatusChange.Source.APP,
                user_uid=user_data.get("uid") or "",
                user_email=user_data.get("email") or "",
                user_display_name=user_data.get("displayName") or "",
            )

            machine.refresh_from_db()

        return Response({
            "message": "Status da máquina atualizado com sucesso.",
            "machine": MachineDetailSerializer(machine).data,
            "status_change": {
                "from_status": old_status,
                "to_status": new_status,
                "notes": notes,
                "user": {
                    "uid": user_data.get("uid"),
                    "email": user_data.get("email"),
                    "displayName": user_data.get("displayName"),
                },
            },
        })
    
        
class HourmeterReadingViewSet(viewsets.ModelViewSet):
    queryset = (
        HourmeterReading.objects
        .select_related("machine", "machine__fazenda")
        .all()
    )
    serializer_class = HourmeterReadingSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        machine_id = self.request.query_params.get("machine_id")
        fazenda_id = self.request.query_params.get("fazenda_id")

        if machine_id:
            queryset = queryset.filter(machine_id=machine_id)

        if fazenda_id:
            queryset = queryset.filter(machine__fazenda_id=fazenda_id)

        return queryset.order_by("-measured_at", "-id")


class MaintenanceRecordViewSet(viewsets.ModelViewSet):
    queryset = (
        MaintenanceRecord.objects
        .select_related("machine", "machine__fazenda")
        .all()
    )
    serializer_class = MaintenanceRecordSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        machine_id = self.request.query_params.get("machine_id")
        fazenda_id = self.request.query_params.get("fazenda_id")

        if machine_id:
            queryset = queryset.filter(machine_id=machine_id)

        if fazenda_id:
            queryset = queryset.filter(machine__fazenda_id=fazenda_id)

        return queryset.order_by("-performed_at", "-id")


class MachineAlertRuleViewSet(viewsets.ModelViewSet):
    queryset = (
        MachineAlertRule.objects
        .select_related("machine", "machine__fazenda")
        .prefetch_related("managers")
        .all()
    )
    serializer_class = MachineAlertRuleSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        machine_id = self.request.query_params.get("machine_id")
        fazenda_id = self.request.query_params.get("fazenda_id")

        if machine_id:
            queryset = queryset.filter(machine_id=machine_id)

        if fazenda_id:
            queryset = queryset.filter(machine__fazenda_id=fazenda_id)

        return queryset.order_by("machine__identifier")


class MaintenancePlanViewSet(viewsets.ModelViewSet):
    queryset = MaintenancePlan.objects.prefetch_related("farms").all()
    serializer_class = MaintenancePlanSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        fazenda_id = self.request.query_params.get("fazenda_id")
        machine_type = self.request.query_params.get("machine_type")
        active = self.request.query_params.get("active")

        if fazenda_id:
            queryset = queryset.filter(farms__id=fazenda_id)

        if active in ["true", "1", "yes"]:
            queryset = queryset.filter(is_active=True)

        queryset = queryset.distinct().order_by("interval_hours", "name")

        if machine_type:
            matching_ids = []

            for plan in queryset:
                selected_machine_types = plan.machine_types or []

                if not selected_machine_types or machine_type in selected_machine_types:
                    matching_ids.append(plan.id)

            queryset = MaintenancePlan.objects.filter(id__in=matching_ids).prefetch_related("farms")

        return queryset
