CREATE OR REPLACE FUNCTION find_user_id_by_email(p_email TEXT)
RETURNS UUID
LANGUAGE sql
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT id
    FROM users
    WHERE lower(email) = lower(p_email)
    LIMIT 1;
$$;

GRANT EXECUTE ON FUNCTION find_user_id_by_email(TEXT) TO escence_app;
