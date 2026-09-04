class Authentication:
    const secret_key: string = 's3cr3t'
    pub token_expiry: int32 = 3600

    static fn generate_token(user_id: int32) -> string:
        # Logic to generate a token using the secret_key and user_id
        return `generated_token_for_{user_id.to_string()}`


fn main() -> none:
    if Authentication.token_expiry > 0:
        let token: string = Authentication.generate_token(42)