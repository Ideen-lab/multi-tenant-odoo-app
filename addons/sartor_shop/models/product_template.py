from odoo import api, fields, models


class ProductTemplate(models.Model):
    """Inherit (not modify) product.template — only ADDS Sartor fields.

    Products stay as real power-module products: they appear in Inventory,
    Sales, and the website shop exactly like any other product. These fields
    just mark which ones belong to the Sartor shop and their publish state.
    """

    _inherit = "product.template"

    sartor_shop_id = fields.Many2one(
        "sartor.shop", "Sartor Shop", ondelete="set null", index=True,
    )
    sartor_published = fields.Boolean(
        "Published on Sartor", default=False,
        help="Include this product when syncing listings to the Sartor marketplace.",
    )
    sartor_has_video = fields.Boolean("Has Video")
    sartor_sizes = fields.Char(
        "Sartor Sizes",
        help="Comma-separated size labels shown in the Sartor app, e.g. 'XS,S,M,L,XL'.",
    )
    sartor_colors = fields.Char(
        "Sartor Colors",
        help="Comma-separated color names shown in the Sartor app, e.g. 'Black,White,Beige'.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        """Auto-link products created from the Sartor Products menu to the shop."""
        # Detect "came from Sartor menu" via context set in the action.
        if self.env.context.get("from_sartor_menu"):
            shop = self.env["sartor.shop"].get_or_create_singleton()
            for vals in vals_list:
                vals.setdefault("sartor_shop_id", shop.id)
        return super().create(vals_list)
