    fn check_regex_argument(self, node: Node) -> None:
        let value = node
        loop value.kind == 'Parenthesized':
            value := value.children.get(0)
        if value.kind != 'StringLiteral':
            return
        let decoded = decode_source_text(value.value)
        let pattern: Option[string] = match decoded:
            Ok(text) => text
            Err(_) => None
        if pattern is not string:
            return
        let problem: Option[RegexError] = match regex.parse(pattern):
            Ok(_) => None
            Err(issue) => issue
        if problem is RegexError:
            self.error(value.token, 'E0399', `Wrong pattern at position {problem.position}: {problem.message}`)
