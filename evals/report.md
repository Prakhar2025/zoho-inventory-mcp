# Eval report

Run: 2026-12-30T14:25:35+00:00 | model: global.amazon.nova-2-lite-v1:0 | result: 16/16 passed

| Case | Result | Tools used | Notes |
| --- | --- | --- | --- |
| catalog_overview | PASS | inventory_list_items | - |
| catalog_full_listing | PASS | inventory_list_items | - |
| catalog_count | PASS | inventory_list_items | - |
| item_search_by_name | PASS | inventory_search_items | - |
| item_search_by_sku | PASS | inventory_search_items | - |
| item_get_full_details | PASS | inventory_get_item, inventory_search_items | - |
| negative_product_query | PASS | inventory_search_items | - |
| orders_by_customer | PASS | orders_get_sales_order, orders_search_sales_orders | - |
| orders_by_customer_totals | PASS | orders_search_sales_orders | - |
| draft_orders | PASS | orders_list_sales_orders | - |
| confirmed_awaiting_fulfillment | PASS | orders_list_sales_orders | - |
| recent_orders | PASS | orders_list_sales_orders | - |
| order_by_number | PASS | orders_get_sales_order | - |
| negative_customer_query | PASS | orders_search_sales_orders | - |
| confirmed_order_value | PASS | orders_list_sales_orders | - |
| items_within_customer_orders | PASS | orders_get_sales_order, orders_search_sales_orders | - |

## Answers

### catalog_overview (PASS)

> What products do we sell, and what do they cost? One line per product.

We sell the following products and their prices:

- Ajrah Print Doormat LK-DOOR-008: Rs. 799
- Block Print Napkin Set (6 pcs) LK-NAP-006: Rs. 449
- Chikankari Cushion Cover (Single) LK-CUS-007: Rs. 599
- Dhurrie Jute Rug (5x8 ft) LK-RUG-005: Rs. 2799
- Handloom Cotton Curtains (Set of 2) LK-CUR-002: Rs. 1249
- Jaipur Block Print Bedsheet (Queen) LK-BED-001: Rs. 1899
- Kalamkari Table Runner LK-TAB-003: Rs. 649
- Warli Art Cushion Covers (Set of 5) LK-CUS-004: Rs. 999

### catalog_full_listing (PASS)

> List every product in the catalog with its price.

Here are all the products in the LoomKart catalog along with their prices:

1. **Ajrah Print Doormat** - LK-DOOR-008 - Rs. 799.00  
2. **Block Print Napkin Set (6 pcs)** - LK-NAP-006 - Rs. 449.00  
3. **Chikankari Cushion Cover (Single)** - LK-CUS-007 - Rs. 599.00  
4. **Dhurrie Jute Rug (5x8 ft)** - LK-RUG-005 - Rs. 2,799.00  
5. **Handloom Cotton Curtains (Set of 2)** - LK-CUR-002 - Rs. 1,249.00  
6. **Jaipur Block Print Bedsheet (Queen)** - LK-BED-001 - Rs. 1,899.00  
7. **Kalamkari Table Runner** - LK-TAB-003 - Rs. 649.00  
8. **Warli Art Cushion Covers (Set of 5)** - LK-CUS-004 - Rs. 999.00

### catalog_count (PASS)

> How many products are in the catalog?

The catalog contains **8** products.

Here are the items:
1. Ajrah Print Doormat - LK-DOOR-008 - Rs. 799
2. Block Print Napkin Set (6 pcs) - LK-NAP-006 - Rs. 449
3. Chikankari Cushion Cover (Single) - LK-CUS-007 - Rs. 599
4. Dhurrie Jute Rug (5x8 ft) - LK-RUG-005 - Rs. 2,799
5. Handloom Cotton Curtains (Set of 2) - LK-CUR-002 - Rs. 1,249
6. Jaipur Block Print Bedsheet (Queen) - LK-BED-001 - Rs. 1,899
7. Kalamkari Table Runner - LK-TAB-003 - Rs. 649
8. Warli Art Cushion Covers (Set of 5) - LK-CUS-004 - Rs. 999

### item_search_by_name (PASS)

> Do we stock jaipur bedsheets?

Yes, we stock **Jaipur Block Print Bedsheet (Queen)** with SKU LK-BED-001, priced at Rs. 1,899.00.

### item_search_by_sku (PASS)

> Look up item LK-RUG-005 for me.

Found item **LK-RUG-005**:

- **Name:** Dhurrie Jute Rug (5x8 ft)
- **SKU:** LK-RUG-005
- **Rate:** Rs. 2,799.00
- **Status:** active

Let me know if you need further details or want to check stock availability.

### item_get_full_details (PASS)

> I have the SKU LK-BED-001 but I need the internal item id and the exact rate. Look it up properly: first find the item, then fetch it by id.

The internal item id for SKU LK-BED-001 (Jaipur Block Print Bedsheet (Queen)) is **4209924000000035032** and the exact rate is **Rs. 1899.00**.

### negative_product_query (PASS)

> Do we sell mobile phones?

We don't sell mobile phones - our catalog only includes home goods like bedsheets, rugs, and cushions.

### orders_by_customer (PASS)

> Find any orders from Sneha Iyer and tell me exactly what she bought.

Sneha Iyer has two confirmed orders:

Order LK-SO-005-20260927 (SO-00010) contains:
- 1 × Dhurrie Jute Rug (5x8 ft) – ₹2,799.00
- 1 × Warli Art Cushion Covers (Set of 5) – ₹999.00

Order LK-SO-020-20260912 (SO-00004) contains:
- 2 × Warli Art Cushion Covers (Set of 5) – ₹1,998.00

### orders_by_customer_totals (PASS)

> Show me all orders from Ananya Rao with their totals.

Here are the orders for **Ananya Rao** with their totals:

| Order Number | Date       | Status   | Total (INR) |
|--------------|------------|----------|-------------|
| SO-00012     | 2026-10-01 | draft    | Rs. 1,448.00 |
| SO-00006     | 2026-09-17 | confirmed| Rs. 4,247.00 |

Let me know if you need more details on any specific order.

### draft_orders (PASS)

> Which orders are still in draft status and who placed them?

There are 2 draft orders placed by:

- Ananya Rao (Order #SO-00012)
- Vikram Singh (Order #SO-00011)

### confirmed_awaiting_fulfillment (PASS)

> Which customers have confirmed orders that are not yet fulfilled?

There are 10 confirmed orders, all currently unfilled, for the following customers:

- Sneha Iyer
- Rohan Mehta
- Priya Nair
- Aarav Sharma
- Ananya Rao
- Vikram Singh

(Confirmed order list includes both unique and repeat customers.)

### recent_orders (PASS)

> Show me the 3 most recent orders.

Here are the three most recent orders:

1. **Order SO-00012** (LK-SO-001-20261001)  
   - **Customer:** Ananya Rao  
   - **Date:** 2026-10-01  
   - **Status:** draft  
   - **Total:** ₹1,448.00  

2. **Order SO-00011** (LK-SO-003-20260929)  
   - **Customer:** Vikram Singh  
   - **Date:** 2026-09-29  
   - **Status:** draft  
   - **Total:** ₹1,899.00  

3. **Order SO-00010** (LK-SO-005-20260927)  
   - **Customer:** Sneha Iyer  
   - **Date:** 2026-09-27  
   - **Status:** confirmed  
   - **Total:** ₹3,798.00  

Let me know if you'd like to view any of these orders in detail.

### order_by_number (PASS)

> Look up order SO-00005: who placed it, and what are its status and total?

Order **SO-00005** was placed by **Vikram Singh**.  
Its current status is **confirmed**, and the total amount is **Rs. 1,347.00**.

### negative_customer_query (PASS)

> Show me all orders from Ramesh Dubey.

I couldn't find any orders for "Ramesh Dubey" in our system. The search returned zero matching sales orders.

If you're looking for orders from a specific customer, could you please double-check the spelling of the name or provide any additional details like an order number or reference code? This will help me locate the correct orders for you.

### confirmed_order_value (PASS)

> What is the total value of all confirmed orders together?

The total value of all confirmed orders together is **Rs. 24,977.00**.

### items_within_customer_orders (PASS)

> Which LoomKart items appear in Vikram Singh's orders?

Vikram Singh’s orders include:

- Jaipur Block Print Bedsheet (Queen) – SO-00011 (draft)
- Block Print Napkin Set (6 pcs) – SO-00005 (confirmed)
