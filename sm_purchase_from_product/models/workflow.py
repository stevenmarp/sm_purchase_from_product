from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import clean_context


def open_purchase(orders):
    orders.check_access("read")
    result = {"type": "ir.actions.act_window", "name": _("Purchase Orders"), "res_model": "purchase.order", "view_mode": "list,form", "domain": [("id", "in", orders.ids)], "context": {"create": False}}
    if len(orders) == 1:
        result.update({"view_mode": "form", "res_id": orders.id})
    return result


class ProductPurchase(models.TransientModel):
    _name = "sm.product.purchase"
    _description = "Create Purchase Order from Products"
    _check_company_auto = True

    partner_id = fields.Many2one("res.partner", string="Vendor", required=True, check_company=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    product_ids = fields.Many2many("product.product", string="Selected Variants", required=True, readonly=True, check_company=True)
    purchase_id = fields.Many2one("purchase.order", string="Created Purchase Order", readonly=True, copy=False)

    @api.model
    def default_get(self, names):
        values = super().default_get(names)
        if self.env.context.get("active_model") != "product.product":
            raise UserError(_("Open this action from the Product Variants list."))
        products = self.env["product.product"].browse(self.env.context.get("active_ids", [])).exists()
        products.check_access("read")
        values["product_ids"] = [fields.Command.set(products.ids)]
        return values

    def action_create_purchase(self):
        self.ensure_one()
        if not self.env.user.has_group("purchase.group_purchase_user"):
            raise AccessError(_("You need Purchase access to create purchase orders."))
        self.check_access("write")
        self.env.cr.execute("SELECT id FROM sm_product_purchase WHERE id = %s FOR UPDATE", [self.id])
        self.invalidate_recordset()
        self.check_access("write")
        if self.purchase_id:
            return open_purchase(self.purchase_id)
        if self.company_id not in self.env.companies:
            raise AccessError(_("Select one of your allowed companies."))
        self.product_ids.check_access("read")
        self.partner_id.check_access("read")
        self._check_company()
        if not self.product_ids or any(not product.active or not product.purchase_ok for product in self.product_ids):
            raise UserError(_("Select active product variants that can be purchased."))
        with self.env.cr.savepoint():
            order = self.env["purchase.order"].with_context(clean_context(self.env.context)).with_company(self.company_id).create({"partner_id": self.partner_id.id, "company_id": self.company_id.id, "state": "draft"})
            order.onchange_partner_id()
            lines = self.env["purchase.order.line"].with_context(clean_context(self.env.context)).with_company(self.company_id)
            for product in self.product_ids:
                line = lines.create({"order_id": order.id, "product_id": product.id, "product_qty": 1, "product_uom_id": product.uom_id.id})
                line._compute_tax_id()
                line._compute_price_unit_and_date_planned_and_name()
            self.purchase_id = order
        return open_purchase(order)
