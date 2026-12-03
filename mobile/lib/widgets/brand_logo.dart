import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';

/// The supplied LeadGenius logo, kept in its original colors and proportions.
class BrandLogo extends StatelessWidget {
  const BrandLogo({super.key, this.size = 40});

  final double size;

  @override
  Widget build(BuildContext context) => Semantics(
    label: 'LeadGenius logo',
    image: true,
    child: SizedBox.square(
      dimension: size,
      child: Lottie.asset(
        'assets/sie.json',
        fit: BoxFit.contain,
        animate: !MediaQuery.disableAnimationsOf(context),
      ),
    ),
  );
}
