import java.io.*;
import org.eclipse.rdf4j.model.Model;
import org.eclipse.rdf4j.rio.*;
public class Export {
  public static void main(String[] a) throws Exception {
    Model model;
    try (InputStream in = new FileInputStream(a[0])) { model = Rio.parse(in, "", RDFFormat.TURTLE); }
    model.setNamespace("", "https://example.test/pets#");
    try (OutputStream out = new FileOutputStream(a[1])) { Rio.write(model, out, RDFFormat.JSONLD); }
  }
}
