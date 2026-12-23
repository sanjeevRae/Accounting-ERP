from django.db import migrations

def upgrade(apps,schema_editor):
    Company=apps.get_model("books","Company")
    Warehouse=apps.get_model("books","Warehouse")
    Account=apps.get_model("books","Account")
    for c in Company.objects.all():
        Warehouse.objects.get_or_create(company=c,name="Main")
        for code,name,kind in [
            ("1400","Supplier advances","Asset"),("2400","Customer advances","Liability"),
            ("3300","Opening balance offset","Equity"),("4200","Asset disposal gains","Income"),
            ("5800","Inventory adjustments","Expense"),("5901","Asset disposal losses","Expense")]:
            account,_=Account.objects.get_or_create(company=c,code=code,defaults={"name":name,"kind":kind})
            if (account.name,account.kind)!=(name,kind):
                raise RuntimeError(f"Reserved account {code} conflicts in company {c.id}. Review before migration.")

class Migration(migrations.Migration):
    dependencies=[("books","0003_accessattempt_company_require_po_movement_warehouse_and_more")]
    operations=[migrations.RunPython(upgrade,migrations.RunPython.noop)]
