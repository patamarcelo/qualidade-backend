from django.db import migrations, models
import django.db.models.deletion


def migrate_ownership(apps, schema_editor):
    Warehouse = apps.get_model("diamante", "FarmWarehouse")
    Link = apps.get_model("diamante", "FarmWarehouseProject")
    Movement = apps.get_model("diamante", "FarmStockMovement")
    Pending = apps.get_model("diamante", "FarmStockPending")
    db = schema_editor.connection.alias
    if Pending.objects.using(db).filter(state="pending").exists():
        raise RuntimeError("Recupere todas as operações pendentes antes de migrar.")
    for w in Warehouse.objects.using(db).select_related("projeto").all():
        w.fazenda_id = w.projeto.fazenda_id
        w.save(using=db, update_fields=["fazenda"])
        Link.objects.using(db).create(warehouse_id=w.pk, projeto_id=w.projeto_id, is_default=w.is_default)
        Movement.objects.using(db).filter(warehouse_id=w.pk).update(projeto_id=w.projeto_id)
        Pending.objects.using(db).filter(warehouse_id=w.pk).update(projeto_id=w.projeto_id)
    # Flush deferred FK checks before altering the updated tables in PostgreSQL.
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class Migration(migrations.Migration):
    dependencies = [("diamante", "0155_protheus_integration_event")]
    operations = [
        migrations.AddField(model_name="farmwarehouse", name="fazenda", field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="farm_warehouses", to="diamante.fazenda")),
        migrations.AddField(model_name="farmstockmovement", name="projeto", field=models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.PROTECT, to="diamante.projeto")),
        migrations.AddField(model_name="farmstockpending", name="projeto", field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to="diamante.projeto")),
        migrations.CreateModel(name="FarmWarehouseProject", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("is_default", models.BooleanField(default=False)),
            ("active", models.BooleanField(default=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("warehouse", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="project_links", to="diamante.farmwarehouse")),
            ("projeto", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.projeto")),
        ]),
        migrations.RunPython(migrate_ownership),
        migrations.RemoveConstraint(model_name="farmwarehouse", name="farm_wh_project_name"),
        migrations.RemoveConstraint(model_name="farmwarehouse", name="farm_wh_one_default"),
        migrations.RemoveConstraint(model_name="farmwarehouse", name="farm_wh_default_active"),
        migrations.RemoveField(model_name="farmwarehouse", name="projeto"),
        migrations.RemoveField(model_name="farmwarehouse", name="is_default"),
        migrations.AlterField(model_name="farmwarehouse", name="fazenda", field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="farm_warehouses", to="diamante.fazenda")),
        migrations.AlterField(model_name="farmstockpending", name="projeto", field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.projeto")),
        migrations.AddField(model_name="farmwarehouse", name="projetos", field=models.ManyToManyField(related_name="farm_warehouses", through="diamante.FarmWarehouseProject", to="diamante.projeto")),
        migrations.AddConstraint(model_name="farmwarehouse", constraint=models.UniqueConstraint(fields=["fazenda", "name"], name="farm_wh_farm_name")),
        migrations.AddConstraint(model_name="farmwarehouse", constraint=models.UniqueConstraint(fields=["filial", "armazem"], condition=~models.Q(filial="") & ~models.Q(armazem=""), name="farm_wh_erp_destination")),
        migrations.AddConstraint(model_name="farmwarehouseproject", constraint=models.UniqueConstraint(fields=["warehouse", "projeto"], name="farm_wh_project_link")),
        migrations.AddConstraint(model_name="farmwarehouseproject", constraint=models.UniqueConstraint(fields=["projeto"], condition=models.Q(is_default=True), name="farm_wh_link_one_default")),
        migrations.AddConstraint(model_name="farmwarehouseproject", constraint=models.CheckConstraint(check=models.Q(is_default=False) | models.Q(active=True), name="farm_wh_link_default_active")),
    ]
