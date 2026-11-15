ALTER TABLE public.episodes
  ADD COLUMN IF NOT EXISTS product_advised text,
  ADD COLUMN IF NOT EXISTS price_quoted_vnd bigint,
  ADD COLUMN IF NOT EXISTS promo_code text;
